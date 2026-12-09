// SPDX-License-Identifier: GPL-2.0
/*
 * myeos_us: the phone's ultrasound proximity sensor, for MyeOS Linux.
 *
 * The OnePlus 7 Pro has no proximity sensor of the usual kind. A program in
 * the audio DSP (Elliptic Labs') plays a tone of 21 to 23 kHz through the
 * earpiece, listens with the top microphone and says "near" or "far"
 * (docs/CALLS.md, "The screen at the ear"). It is two modules of the DSP's
 * audio front end (AFE). Android's kernel has a driver that sets their
 * parameters and takes their messages; mainline's q6afe has a call for
 * neither, and it owns the one channel to the AFE service. So this module
 *
 *  - puts a kprobe on q6afe's handler for what the DSP sends, to learn the
 *    AFE service's device from the first message and to read the engine's
 *    messages, which q6afe throws away;
 *  - sends the engine's commands through that device itself (apr_send_pkt),
 *    with a token that is no port's, so that q6afe ignores their results.
 *
 * /dev/myeos-ultrasound:
 *
 *   write "on"    the engine's mode for the earpiece, "on", and the start of
 *                 its output pseudo-port. This has to come BEFORE the DSP's
 *                 port SLIMBUS_2_TX is started: the engine starts with that
 *                 port, and only if it has been switched on by then. The
 *                 port starts when the sound device behind the link "SLIM
 *                 Capture 2" is opened and started (us-link-image.py adds
 *                 the link), with a microphone routed to the codec's AIF2_CAP.
 *   write "off"   the reverse. Closing the file does it too.
 *   read          waits for the engine's next answer: "near\n" or "far\n".
 *                 The first comes about 0.3 s after the port has started.
 *
 * One opener at a time has it on. The earpiece's port (the voice call's, or
 * any sound) has to be running for the tone to come out.
 *
 * Load it once the sound card is there, not at start-up: it needs q6afe
 * loaded for its probe, and q6afe loaded before the audio DSP is ready hangs
 * the DSP on this phone (no sound card, and a shutdown that takes eight
 * minutes). The udev rule in myeos-call-audio loads it when the card appears.
 */
#include <linux/fs.h>
#include <linux/kprobes.h>
#include <linux/miscdevice.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/poll.h>
#include <linux/slab.h>
#include <linux/soc/qcom/apr.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>
#include <linux/wait.h>

#define AFE_PORT_CMD_SET_PARAM_V2	0x000100EF
#define AFE_PSEUDOPORT_CMD_START	0x000100CF
#define AFE_PSEUDOPORT_CMD_STOP		0x000100D0
#define AFE_PORT_ID_SLIMBUS_2_TX	0x4005
#define AFE_PORT_ID_PSEUDOPORT_01	0x8001

/* from Android's kernel for this phone: techpack/audio/include/dsp/apr_elliptic.h and elliptic/ */
#define ELUS_OPCODE			0x0FF10204	/* the engine's messages */
#define ELUS_MODULE_TX			0x0F010201
#define ELUS_SET_PARAMS			2
#define ELUS_PARAM_SENSORHUB		16		/* a message with near or far in it */
#define ELUS_TYPE_OPERATION_MODE	5
#define ELUS_MODE_EARPIECE		693		/* mixer_paths.xml, the "handset" path */

#define US_TOKEN			0x00E1E106	/* no AFE port's, and not q6afe's clock token */

struct afe_port_param_data_v2 {
	u32 module_id;
	u32 param_id;
	u16 param_size;
	u16 reserved;
} __packed;

struct afe_port_cmd_set_param_v2 {
	u16 port_id;
	u16 payload_size;
	u32 payload_address_lsw;
	u32 payload_address_msw;
	u32 mem_map_handle;
} __packed;

struct us_file {
	unsigned int heard;	/* the last answer this reader has had */
	bool on;
};

static struct apr_device *afe_dev;

static DEFINE_SPINLOCK(lock);		/* what the kprobe writes */
static bool near;
static unsigned int answers;		/* counts the engine's near/far messages */
static u32 result_status;
static unsigned int results;		/* counts the results of our commands */
static DECLARE_WAIT_QUEUE_HEAD(answer_wait);
static DECLARE_WAIT_QUEUE_HEAD(result_wait);

static DEFINE_MUTEX(cmd_lock);		/* one command at a time, and who has it on */
static struct us_file *owner;

static int seen(struct kprobe *p, struct pt_regs *regs)
{
	struct apr_device *adev = (struct apr_device *)regs->regs[0];
	const struct apr_resp_pkt *pkt = (const struct apr_resp_pkt *)regs->regs[1];
	unsigned long flags;

	if (!adev || !pkt)
		return 0;
	if (!READ_ONCE(afe_dev)) {
		get_device(&adev->dev);
		WRITE_ONCE(afe_dev, adev);
	}
	if (!pkt->payload)
		return 0;
	if (pkt->hdr.opcode == ELUS_OPCODE && pkt->payload_size >= 13) {
		const u32 *w = pkt->payload;

		if (w[0] != ELUS_MODULE_TX || w[1] != ELUS_PARAM_SENSORHUB)
			return 0;
		spin_lock_irqsave(&lock, flags);
		near = ((const u8 *)pkt->payload)[12] == 0;	/* as Android's send_event_to_user() reads it */
		answers++;
		spin_unlock_irqrestore(&lock, flags);
		wake_up_interruptible(&answer_wait);
	} else if (pkt->hdr.opcode == APR_BASIC_RSP_RESULT && pkt->hdr.token == US_TOKEN &&
		   pkt->payload_size >= (int)sizeof(struct aprv2_ibasic_rsp_result_t)) {
		const struct aprv2_ibasic_rsp_result_t *res = pkt->payload;

		spin_lock_irqsave(&lock, flags);
		result_status = res->status;
		results++;
		spin_unlock_irqrestore(&lock, flags);
		wake_up(&result_wait);
	}
	return 0;
}

static struct kprobe probe = {
	.symbol_name = "q6afe_callback",
	.pre_handler = seen,
};

/* one AFE command and its result; cmd_lock held */
static int afe_cmd(u32 opcode, const void *payload, int size)
{
	struct apr_device *adev = READ_ONCE(afe_dev);
	struct apr_pkt *pkt;
	unsigned int before;
	int total = APR_HDR_SIZE + ALIGN(size, 4), ret;

	if (!adev)
		return -EAGAIN;		/* nothing has come from the AFE service yet: play or record something */
	pkt = kzalloc(total, GFP_KERNEL);
	if (!pkt)
		return -ENOMEM;
	pkt->hdr.hdr_field = APR_HDR_FIELD(APR_MSG_TYPE_SEQ_CMD, APR_HDR_LEN(APR_HDR_SIZE), APR_PKT_VER);
	pkt->hdr.pkt_size = total;
	pkt->hdr.token = US_TOKEN;
	pkt->hdr.opcode = opcode;
	memcpy(pkt->payload, payload, size);
	before = READ_ONCE(results);
	ret = apr_send_pkt(adev, pkt);
	kfree(pkt);
	if (ret < 0)
		return ret;
	if (!wait_event_timeout(result_wait, READ_ONCE(results) != before, HZ / 2))
		return -ETIMEDOUT;
	return READ_ONCE(result_status) ? -EIO : 0;
}

static int engine_param(const s32 *values, int count)
{
	struct {
		struct afe_port_cmd_set_param_v2 cmd;
		struct afe_port_param_data_v2 pd;
		s32 values[4];
	} __packed m = {};

	m.cmd.port_id = AFE_PORT_ID_SLIMBUS_2_TX;
	m.cmd.payload_size = sizeof(m.pd) + count * sizeof(s32);
	m.pd.module_id = ELUS_MODULE_TX;
	m.pd.param_id = ELUS_SET_PARAMS;
	m.pd.param_size = count * sizeof(s32);
	memcpy(m.values, values, count * sizeof(s32));
	return afe_cmd(AFE_PORT_CMD_SET_PARAM_V2, &m, sizeof(m.cmd) + m.cmd.payload_size);
}

static int pseudo_port(bool start)
{
	u16 m[2] = { AFE_PORT_ID_PSEUDOPORT_01, start ? 1 : 0 };	/* 1: timed by the DSP's audio timer */

	return afe_cmd(start ? AFE_PSEUDOPORT_CMD_START : AFE_PSEUDOPORT_CMD_STOP, m, sizeof(m));
}

static int engine_on(void)
{
	static const s32 mode[3] = { ELUS_TYPE_OPERATION_MODE, ELUS_MODE_EARPIECE, 0 };
	static const s32 on[4] = { 1, 0, 0, 0 };
	int ret;

	ret = engine_param(mode, 3);
	if (!ret)
		ret = engine_param(on, 4);
	if (!ret)
		ret = pseudo_port(true);
	return ret;
}

static void engine_off(void)
{
	static const s32 off[4] = { 0, 0, 0, 0 };

	engine_param(off, 4);
	pseudo_port(false);
}

static int us_open(struct inode *inode, struct file *file)
{
	struct us_file *f = kzalloc(sizeof(*f), GFP_KERNEL);

	if (!f)
		return -ENOMEM;
	f->heard = READ_ONCE(answers);
	file->private_data = f;
	return 0;
}

static int us_release(struct inode *inode, struct file *file)
{
	struct us_file *f = file->private_data;

	mutex_lock(&cmd_lock);
	if (owner == f) {
		engine_off();
		owner = NULL;
	}
	mutex_unlock(&cmd_lock);
	kfree(f);
	return 0;
}

static ssize_t us_write(struct file *file, const char __user *ubuf, size_t len, loff_t *off)
{
	struct us_file *f = file->private_data;
	char word[8] = {};
	int ret;

	if (len == 0 || len >= sizeof(word))
		return -EINVAL;
	if (copy_from_user(word, ubuf, len))
		return -EFAULT;
	strim(word);
	mutex_lock(&cmd_lock);
	if (!strcmp(word, "on")) {
		if (owner && owner != f) {
			ret = -EBUSY;
		} else {
			ret = engine_on();
			if (ret)
				engine_off();
			else
				owner = f;
		}
	} else if (!strcmp(word, "off")) {
		ret = 0;
		if (owner == f) {
			engine_off();
			owner = NULL;
		}
	} else {
		ret = -EINVAL;
	}
	mutex_unlock(&cmd_lock);
	return ret ? ret : len;
}

static ssize_t us_read(struct file *file, char __user *ubuf, size_t len, loff_t *off)
{
	struct us_file *f = file->private_data;
	unsigned long flags;
	const char *word;
	bool is_near;
	size_t n;

	if (READ_ONCE(answers) == f->heard) {
		if (file->f_flags & O_NONBLOCK)
			return -EAGAIN;
		if (wait_event_interruptible(answer_wait, READ_ONCE(answers) != f->heard))
			return -ERESTARTSYS;
	}
	spin_lock_irqsave(&lock, flags);
	is_near = near;
	f->heard = answers;
	spin_unlock_irqrestore(&lock, flags);
	word = is_near ? "near\n" : "far\n";
	n = min(len, strlen(word));
	if (copy_to_user(ubuf, word, n))
		return -EFAULT;
	return n;
}

static __poll_t us_poll(struct file *file, poll_table *wait)
{
	struct us_file *f = file->private_data;

	poll_wait(file, &answer_wait, wait);
	return READ_ONCE(answers) != f->heard ? EPOLLIN | EPOLLRDNORM : 0;
}

static const struct file_operations us_fops = {
	.owner = THIS_MODULE,
	.open = us_open,
	.release = us_release,
	.read = us_read,
	.write = us_write,
	.poll = us_poll,
	.llseek = noop_llseek,
};

static struct miscdevice us_dev = {
	.minor = MISC_DYNAMIC_MINOR,
	.name = "myeos-ultrasound",
	.fops = &us_fops,
	.mode = 0600,
};

static int __init us_init(void)
{
	int ret = register_kprobe(&probe);

	if (ret) {
		pr_err("myeos_us: no probe on q6afe_callback (%d); is q6afe loaded?\n", ret);
		return ret;
	}
	ret = misc_register(&us_dev);
	if (ret)
		unregister_kprobe(&probe);
	return ret;
}

static void __exit us_exit(void)
{
	misc_deregister(&us_dev);
	unregister_kprobe(&probe);
	if (afe_dev)
		put_device(&afe_dev->dev);
}

module_init(us_init);
module_exit(us_exit);
MODULE_DESCRIPTION("MyeOS: the OnePlus 7 Pro's ultrasound proximity sensor");
MODULE_LICENSE("GPL");
