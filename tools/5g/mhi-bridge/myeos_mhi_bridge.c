// SPDX-License-Identifier: GPL-2.0
/*
 * myeos_mhi_bridge: hands an MHI channel pair to userspace as a character
 * device, so that the protocol spoken on it can be served from a script
 * before it has a kernel driver of its own.
 *
 * Written for the Sahara channel of the SDX50M 5G modem in the OnePlus 7 Pro
 * 5G. The modem's loader asks the host for its firmware images on that
 * channel; tools/5g/sahara-server.py answers it through this device.
 *
 *   read()   returns one packet from the modem. A packet larger than the
 *            buffer passed in is continued by the following reads. Returns
 *            0 once the channel has gone away.
 *   write()  sends the bytes as one transfer, split over as many MHI buffers
 *            as it takes, and returns when the modem has taken them all.
 *   poll()   readable when a packet is waiting.
 *
 * The channels are started when the device node is opened and reset when it
 * is closed. One opener at a time.
 */

#include <linux/device.h>
#include <linux/fs.h>
#include <linux/kref.h>
#include <linux/list.h>
#include <linux/mhi.h>
#include <linux/minmax.h>
#include <linux/miscdevice.h>
#include <linux/mod_devicetable.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#define BRIDGE_MAX_MTU		0xffffU	/* a buffer's length field is 16 bits */
#define BRIDGE_MIN_MTU		512U
#define BRIDGE_RX_BUFS		8
#define BRIDGE_MAX_WRITE	(64U << 20)

static unsigned int mtu = 0x8000;
module_param(mtu, uint, 0444);
MODULE_PARM_DESC(mtu, "Largest MHI buffer in bytes (default 0x8000, the size Android uses for Sahara)");

static unsigned int tx_timeout_ms = 30000;
module_param(tx_timeout_ms, uint, 0644);
MODULE_PARM_DESC(tx_timeout_ms, "How long a write waits for the modem to take the data");

static bool debug;
module_param(debug, bool, 0644);
MODULE_PARM_DESC(debug, "Log every packet");

struct bridge_rx {
	struct list_head node;
	void *buf;
	size_t len;
	size_t off;
};

struct bridge {
	struct kref ref;
	struct mhi_device *mhi_dev;
	struct miscdevice misc;
	char name[48];
	size_t mtu;
	bool has_ul;		/* some channels run in one direction only */
	bool has_dl;

	/*
	 * Guards the state below and every call into MHI from a file
	 * operation: mhi_dev must not be used once gone is set.
	 */
	struct mutex lock;
	bool gone;		/* the MHI device has been removed */
	bool opened;
	bool started;		/* channels are prepared */

	struct mutex read_lock;	/* one reader at a time */
	spinlock_t rx_lock;	/* rx_ready and the fields of rx[] */
	struct list_head rx_ready;
	struct bridge_rx rx[BRIDGE_RX_BUFS];
	wait_queue_head_t rx_wq;

	struct mutex write_lock;	/* one writer at a time */
	spinlock_t tx_lock;	/* tx_pending, tx_status */
	unsigned int tx_max;	/* buffers the transmit ring holds */
	unsigned int tx_pending;
	int tx_status;
	wait_queue_head_t tx_wq;
};

static void bridge_free(struct kref *ref)
{
	kfree(container_of(ref, struct bridge, ref));
}

/* Runs in atomic context */
static void bridge_dl_cb(struct mhi_device *mhi_dev, struct mhi_result *res)
{
	struct bridge *br = dev_get_drvdata(&mhi_dev->dev);
	struct bridge_rx *rx = NULL;
	unsigned long flags;
	int i;

	spin_lock_irqsave(&br->rx_lock, flags);
	for (i = 0; i < BRIDGE_RX_BUFS; i++) {
		if (br->rx[i].buf && br->rx[i].buf == res->buf_addr) {
			rx = &br->rx[i];
			break;
		}
	}
	/* -ENOTCONN: the channel was reset and is handing the buffer back */
	if (!rx || res->transaction_status == -ENOTCONN) {
		spin_unlock_irqrestore(&br->rx_lock, flags);
		return;
	}
	rx->len = res->bytes_xferd;
	rx->off = 0;
	list_add_tail(&rx->node, &br->rx_ready);
	spin_unlock_irqrestore(&br->rx_lock, flags);

	/*
	 * -EOVERFLOW: the modem's packet did not fit this buffer and goes on
	 * in the next one. Normal for bulk data, which is read as a stream.
	 */
	if (res->transaction_status && res->transaction_status != -EOVERFLOW)
		dev_warn(&mhi_dev->dev, "rx: %zu bytes, status %d\n",
			 res->bytes_xferd, res->transaction_status);
	else if (debug)
		dev_info(&mhi_dev->dev, "rx: %zu bytes: %*ph\n",
			 res->bytes_xferd, (int)min_t(size_t, res->bytes_xferd, 32),
			 res->buf_addr);

	wake_up_interruptible(&br->rx_wq);
}

/* Runs in atomic context */
static void bridge_ul_cb(struct mhi_device *mhi_dev, struct mhi_result *res)
{
	struct bridge *br = dev_get_drvdata(&mhi_dev->dev);
	unsigned long flags;

	kfree(res->buf_addr);

	spin_lock_irqsave(&br->tx_lock, flags);
	if (res->transaction_status && !br->tx_status)
		br->tx_status = res->transaction_status;
	if (br->tx_pending)
		br->tx_pending--;
	spin_unlock_irqrestore(&br->tx_lock, flags);

	wake_up(&br->tx_wq);
}

/* Give a receive buffer (back) to the modem */
static int bridge_queue_rx(struct bridge *br, struct bridge_rx *rx)
{
	int ret;

	mutex_lock(&br->lock);
	if (br->gone || !br->started)
		ret = -ENODEV;
	else
		ret = mhi_queue_buf(br->mhi_dev, DMA_FROM_DEVICE, rx->buf,
				    br->mtu, MHI_EOT);
	mutex_unlock(&br->lock);

	return ret;
}

static bool bridge_rx_waiting(struct bridge *br)
{
	unsigned long flags;
	bool waiting;

	spin_lock_irqsave(&br->rx_lock, flags);
	waiting = !list_empty(&br->rx_ready);
	spin_unlock_irqrestore(&br->rx_lock, flags);

	return waiting;
}

static ssize_t bridge_read(struct file *file, char __user *ubuf, size_t count,
			   loff_t *ppos)
{
	struct bridge *br = file->private_data;
	struct bridge_rx *rx;
	unsigned long flags;
	ssize_t ret;
	size_t n;

	if (!count)
		return 0;
	if (!br->has_dl)
		return -EOPNOTSUPP;

	ret = mutex_lock_interruptible(&br->read_lock);
	if (ret)
		return ret;

	for (;;) {
		spin_lock_irqsave(&br->rx_lock, flags);
		rx = list_first_entry_or_null(&br->rx_ready, struct bridge_rx,
					      node);
		spin_unlock_irqrestore(&br->rx_lock, flags);

		if (rx && rx->len) {
			break;
		} else if (rx) {
			/* an empty packet: nothing to hand over */
			spin_lock_irqsave(&br->rx_lock, flags);
			list_del(&rx->node);
			spin_unlock_irqrestore(&br->rx_lock, flags);
			bridge_queue_rx(br, rx);
			continue;
		}

		if (READ_ONCE(br->gone)) {
			ret = 0;
			goto out;
		}
		if (file->f_flags & O_NONBLOCK) {
			ret = -EAGAIN;
			goto out;
		}
		ret = wait_event_interruptible(br->rx_wq,
					       bridge_rx_waiting(br) ||
					       READ_ONCE(br->gone));
		if (ret)
			goto out;
	}

	/*
	 * The packet stays at the head of the list while it is copied: only
	 * a reader removes entries and read_lock allows one reader.
	 */
	n = min(count, rx->len - rx->off);
	if (copy_to_user(ubuf, rx->buf + rx->off, n)) {
		ret = -EFAULT;
		goto out;
	}
	rx->off += n;
	ret = n;

	if (rx->off >= rx->len) {
		spin_lock_irqsave(&br->rx_lock, flags);
		list_del(&rx->node);
		spin_unlock_irqrestore(&br->rx_lock, flags);
		bridge_queue_rx(br, rx);
	}
out:
	mutex_unlock(&br->read_lock);
	return ret;
}

static bool bridge_tx_room(struct bridge *br)
{
	unsigned long flags;
	bool room;

	spin_lock_irqsave(&br->tx_lock, flags);
	room = br->tx_pending < br->tx_max;
	spin_unlock_irqrestore(&br->tx_lock, flags);

	return room;
}

static bool bridge_tx_idle(struct bridge *br)
{
	unsigned long flags;
	bool idle;

	spin_lock_irqsave(&br->tx_lock, flags);
	idle = !br->tx_pending;
	spin_unlock_irqrestore(&br->tx_lock, flags);

	return idle;
}

static ssize_t bridge_write(struct file *file, const char __user *ubuf,
			    size_t count, loff_t *ppos)
{
	struct bridge *br = file->private_data;
	unsigned long timeout = msecs_to_jiffies(tx_timeout_ms);
	unsigned long flags;
	size_t done = 0;
	long t;
	int ret;

	if (!count)
		return 0;
	if (!br->has_ul)
		return -EOPNOTSUPP;
	if (count > BRIDGE_MAX_WRITE)
		return -EMSGSIZE;

	ret = mutex_lock_interruptible(&br->write_lock);
	if (ret)
		return ret;

	spin_lock_irqsave(&br->tx_lock, flags);
	br->tx_status = 0;
	spin_unlock_irqrestore(&br->tx_lock, flags);

	while (done < count) {
		size_t n = min_t(size_t, count - done, br->mtu);
		enum mhi_flags mflags;
		bool last_slot;
		void *kbuf;

		t = wait_event_interruptible_timeout(br->tx_wq,
						     bridge_tx_room(br) ||
						     READ_ONCE(br->gone),
						     timeout);
		if (t <= 0) {
			ret = t ? t : -ETIMEDOUT;
			break;
		}

		kbuf = kmalloc(n, GFP_KERNEL);
		if (!kbuf) {
			ret = -ENOMEM;
			break;
		}
		if (copy_from_user(kbuf, ubuf + done, n)) {
			kfree(kbuf);
			ret = -EFAULT;
			break;
		}

		mutex_lock(&br->lock);
		if (br->gone || !br->started) {
			ret = -ENODEV;
		} else {
			spin_lock_irqsave(&br->tx_lock, flags);
			br->tx_pending++;
			last_slot = br->tx_pending >= br->tx_max;
			spin_unlock_irqrestore(&br->tx_lock, flags);

			/*
			 * The buffers of one write are chained into a single
			 * transfer. If the ring fills first, the transfer is
			 * closed there and the rest follows as another, as
			 * Android's driver does.
			 */
			if (done + n < count && !last_slot)
				mflags = MHI_CHAIN;
			else
				mflags = MHI_EOT;

			ret = mhi_queue_buf(br->mhi_dev, DMA_TO_DEVICE, kbuf, n,
					    mflags);
			if (ret) {
				spin_lock_irqsave(&br->tx_lock, flags);
				br->tx_pending--;
				spin_unlock_irqrestore(&br->tx_lock, flags);
			}
		}
		mutex_unlock(&br->lock);

		if (ret) {
			kfree(kbuf);
			break;
		}
		done += n;
	}

	if (!ret) {
		t = wait_event_interruptible_timeout(br->tx_wq,
						     bridge_tx_idle(br) ||
						     READ_ONCE(br->gone),
						     timeout);
		if (t <= 0) {
			ret = t ? t : -ETIMEDOUT;
		} else {
			spin_lock_irqsave(&br->tx_lock, flags);
			ret = br->tx_status;
			spin_unlock_irqrestore(&br->tx_lock, flags);
		}
	}

	if (debug || ret)
		pr_info("%s: tx: %zu of %zu bytes, status %d\n", br->name, done,
			count, ret);

	mutex_unlock(&br->write_lock);
	return ret ? ret : done;
}

static __poll_t bridge_poll(struct file *file, poll_table *wait)
{
	struct bridge *br = file->private_data;
	__poll_t mask = EPOLLOUT | EPOLLWRNORM;

	poll_wait(file, &br->rx_wq, wait);

	if (bridge_rx_waiting(br))
		mask |= EPOLLIN | EPOLLRDNORM;
	if (READ_ONCE(br->gone))
		mask |= EPOLLHUP;

	return mask;
}

static void bridge_free_rx(struct bridge *br)
{
	unsigned long flags;
	void *bufs[BRIDGE_RX_BUFS];
	int i;

	spin_lock_irqsave(&br->rx_lock, flags);
	INIT_LIST_HEAD(&br->rx_ready);
	for (i = 0; i < BRIDGE_RX_BUFS; i++) {
		bufs[i] = br->rx[i].buf;
		br->rx[i].buf = NULL;
	}
	spin_unlock_irqrestore(&br->rx_lock, flags);

	for (i = 0; i < BRIDGE_RX_BUFS; i++)
		kfree(bufs[i]);
}

/* Called by the misc core with its mutex held, so br cannot go away here */
static int bridge_open(struct inode *inode, struct file *file)
{
	struct bridge *br = container_of(file->private_data, struct bridge,
					 misc);
	int i, nr, ret;

	mutex_lock(&br->lock);
	if (br->gone) {
		ret = -ENODEV;
		goto out;
	}
	if (br->opened) {
		ret = -EBUSY;
		goto out;
	}

	for (i = 0; i < BRIDGE_RX_BUFS; i++) {
		void *buf = kmalloc(br->mtu, GFP_KERNEL);

		if (!buf) {
			ret = -ENOMEM;
			goto err_free;
		}
		br->rx[i].buf = buf;
	}
	br->tx_pending = 0;
	br->tx_status = 0;

	ret = mhi_prepare_for_transfer(br->mhi_dev);
	if (ret) {
		dev_err(&br->mhi_dev->dev, "starting the channels failed: %d\n",
			ret);
		goto err_free;
	}

	nr = br->has_ul ? mhi_get_free_desc_count(br->mhi_dev, DMA_TO_DEVICE) : 0;
	br->tx_max = max(nr, 1);

	nr = br->has_dl ? mhi_get_free_desc_count(br->mhi_dev, DMA_FROM_DEVICE) : 0;
	nr = min(nr, BRIDGE_RX_BUFS);
	for (i = 0; i < nr; i++) {
		ret = mhi_queue_buf(br->mhi_dev, DMA_FROM_DEVICE, br->rx[i].buf,
				    br->mtu, MHI_EOT);
		if (ret) {
			dev_err(&br->mhi_dev->dev,
				"queueing receive buffer %d failed: %d\n", i,
				ret);
			goto err_stop;
		}
	}

	br->started = true;
	br->opened = true;
	kref_get(&br->ref);
	file->private_data = br;
	mutex_unlock(&br->lock);

	if (debug)
		dev_info(&br->mhi_dev->dev,
			 "opened: %d receive buffers, room for %u to send\n",
			 nr, br->tx_max);

	return stream_open(inode, file);

err_stop:
	mhi_unprepare_from_transfer(br->mhi_dev);
err_free:
	bridge_free_rx(br);
out:
	mutex_unlock(&br->lock);
	return ret;
}

static int bridge_release(struct inode *inode, struct file *file)
{
	struct bridge *br = file->private_data;

	mutex_lock(&br->lock);
	/* Resetting the channels hands every buffer back before they go */
	if (br->started && !br->gone)
		mhi_unprepare_from_transfer(br->mhi_dev);
	br->started = false;
	bridge_free_rx(br);
	br->opened = false;
	mutex_unlock(&br->lock);

	kref_put(&br->ref, bridge_free);
	return 0;
}

static const struct file_operations bridge_fops = {
	.owner = THIS_MODULE,
	.open = bridge_open,
	.release = bridge_release,
	.read = bridge_read,
	.write = bridge_write,
	.poll = bridge_poll,
	.llseek = noop_llseek,
};

static int bridge_probe(struct mhi_device *mhi_dev,
			const struct mhi_device_id *id)
{
	struct bridge *br;
	int ret;

	br = kzalloc(sizeof(*br), GFP_KERNEL);
	if (!br)
		return -ENOMEM;

	kref_init(&br->ref);
	mutex_init(&br->lock);
	mutex_init(&br->read_lock);
	mutex_init(&br->write_lock);
	spin_lock_init(&br->rx_lock);
	spin_lock_init(&br->tx_lock);
	INIT_LIST_HEAD(&br->rx_ready);
	init_waitqueue_head(&br->rx_wq);
	init_waitqueue_head(&br->tx_wq);

	br->mhi_dev = mhi_dev;
	br->has_ul = !!mhi_dev->ul_chan;
	br->has_dl = !!mhi_dev->dl_chan;
	br->mtu = clamp(mtu, BRIDGE_MIN_MTU, BRIDGE_MAX_MTU);
	strscpy(br->name, dev_name(&mhi_dev->dev), sizeof(br->name));

	br->misc.minor = MISC_DYNAMIC_MINOR;
	br->misc.name = br->name;
	br->misc.fops = &bridge_fops;
	br->misc.parent = &mhi_dev->dev;
	br->misc.mode = 0600;

	dev_set_drvdata(&mhi_dev->dev, br);

	ret = misc_register(&br->misc);
	if (ret) {
		kfree(br);
		return ret;
	}

	dev_info(&mhi_dev->dev, "channel %s is at /dev/%s, %zu byte buffers%s\n",
		 id->chan, br->name, br->mtu,
		 !br->has_ul ? ", from the modem only" :
		 !br->has_dl ? ", to the modem only" : "");
	return 0;
}

static void bridge_remove(struct mhi_device *mhi_dev)
{
	struct bridge *br = dev_get_drvdata(&mhi_dev->dev);

	/* No new openers after this */
	misc_deregister(&br->misc);

	mutex_lock(&br->lock);
	WRITE_ONCE(br->gone, true);
	if (br->started) {
		mhi_unprepare_from_transfer(mhi_dev);
		br->started = false;
	}
	mutex_unlock(&br->lock);

	wake_up_all(&br->rx_wq);
	wake_up_all(&br->tx_wq);

	dev_info(&mhi_dev->dev, "channel gone\n");
	kref_put(&br->ref, bridge_free);
}

/*
 * Binding a channel does nothing to the modem; opening its device node
 * starts it. With the SDX50M bound under the QDU100's settings, starting
 * LOOPBACK makes the modem restart (docs/5G.md, stage 3). BL is the loader's
 * log, from the modem only. DIAG is the 5G modem's diagnostic port (its log
 * and debug messages, HDLC framed as on a serial port); x50-up does not
 * bind it.
 */
static const struct mhi_device_id bridge_ids[] = {
	{ .chan = "SAHARA" },
	{ .chan = "EFS" },
	{ .chan = "LOOPBACK" },
	{ .chan = "BL" },
	{ .chan = "DIAG" },
	{}
};
MODULE_DEVICE_TABLE(mhi, bridge_ids);

static struct mhi_driver bridge_driver = {
	.id_table = bridge_ids,
	.probe = bridge_probe,
	.remove = bridge_remove,
	.ul_xfer_cb = bridge_ul_cb,
	.dl_xfer_cb = bridge_dl_cb,
	.driver = {
		.name = "myeos_mhi_bridge",
	},
};
module_mhi_driver(bridge_driver);

MODULE_DESCRIPTION("MHI channel to userspace bridge (MyeOS, SDX50M bring-up)");
MODULE_LICENSE("GPL");
