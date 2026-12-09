// SPDX-License-Identifier: GPL-2.0
/*
 * myeos_elus: a way to talk to the ultrasound proximity engine in the audio
 * DSP from MyeOS Linux, for finding out what it takes (docs/CALLS.md, "The
 * screen at the ear").
 *
 * The engine (Elliptic Labs') is two modules of the DSP's audio front end
 * (AFE). Android's kernel sets parameters on them and takes their answers as
 * AFE messages with an opcode of their own. Mainline's q6afe has a call for
 * neither, and it owns the one channel to the AFE service. So this module
 *
 *  - puts a kprobe on q6afe's handler for what the DSP sends, to learn the
 *    AFE service's device from its first message and to keep a copy of the
 *    answers that q6afe throws away: the engine's messages, and the results
 *    of the commands sent from here;
 *  - sends AFE commands of its own through that device (apr_send_pkt), with
 *    a token that is no port's, so that q6afe ignores their results.
 *
 * It changes nothing in q6afe and nothing in the DSP unless told to:
 *
 *   /sys/kernel/debug/myeos_elus/send   write one line:
 *       set PORT MODULE PARAM HEXBYTES   AFE_PORT_CMD_SET_PARAM_V2, in band
 *       raw OPCODE HEXBYTES              any AFE command, payload as given
 *   /sys/kernel/debug/myeos_elus/log    read: what came back, oldest first
 *
 * Numbers are hexadecimal with or without 0x. elus.py beside this wraps it.
 * A tool for trying, not a driver: it does not check that a port is running.
 */
#include <linux/ctype.h>
#include <linux/debugfs.h>
#include <linux/hex.h>
#include <linux/kprobes.h>
#include <linux/ktime.h>
#include <linux/module.h>
#include <linux/seq_file.h>
#include <linux/slab.h>
#include <linux/soc/qcom/apr.h>
#include <linux/spinlock.h>
#include <linux/uaccess.h>

#define AFE_PORT_CMD_SET_PARAM_V2	0x000100EF
#define ELUS_OPCODE			0x0FF10204
#define ELUS_TOKEN			0x00E1E105	/* no AFE port's, and not the clock token */
#define AFE_VOTE_RSP			0x000100F5	/* q6afe's own, seen all the time: not kept */

#define KEEP		128	/* answers kept */
#define KEEP_BYTES	480	/* of each one's payload: an engine message is this long */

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

struct kept {
	u64 ns;
	u32 opcode, token;
	int size;
	u8 data[KEEP_BYTES];
};

static struct kept ring[KEEP];
static unsigned int ring_next, ring_count;
static DEFINE_SPINLOCK(ring_lock);
static struct apr_device *afe_dev;
static struct dentry *dir;

static int seen(struct kprobe *p, struct pt_regs *regs)
{
	struct apr_device *adev = (struct apr_device *)regs->regs[0];
	const struct apr_resp_pkt *pkt = (const struct apr_resp_pkt *)regs->regs[1];
	const struct aprv2_ibasic_rsp_result_t *res;
	struct kept *k;
	unsigned long flags;

	if (!adev || !pkt)
		return 0;
	if (!READ_ONCE(afe_dev)) {
		get_device(&adev->dev);
		WRITE_ONCE(afe_dev, adev);
	}
	if (pkt->hdr.opcode == AFE_VOTE_RSP)
		return 0;
	if (pkt->hdr.opcode == APR_BASIC_RSP_RESULT) {
		res = pkt->payload;
		/* results of our own commands, and anything that failed */
		if (pkt->hdr.token != ELUS_TOKEN &&
		    !(pkt->payload_size >= (int)sizeof(*res) && res->status))
			return 0;
	}
	spin_lock_irqsave(&ring_lock, flags);
	k = &ring[ring_next];
	ring_next = (ring_next + 1) % KEEP;
	if (ring_count < KEEP)
		ring_count++;
	k->ns = ktime_get_real_ns();
	k->opcode = pkt->hdr.opcode;
	k->token = pkt->hdr.token;
	k->size = pkt->payload_size;
	if (pkt->payload && pkt->payload_size > 0)
		memcpy(k->data, pkt->payload, min_t(int, pkt->payload_size, KEEP_BYTES));
	spin_unlock_irqrestore(&ring_lock, flags);
	return 0;
}

static struct kprobe probe = {
	.symbol_name = "q6afe_callback",
	.pre_handler = seen,
};

static int log_show(struct seq_file *s, void *unused)
{
	struct kept *copy;
	unsigned int i, n, first;
	unsigned long flags;

	copy = kmalloc_array(KEEP, sizeof(*copy), GFP_KERNEL);
	if (!copy)
		return -ENOMEM;
	spin_lock_irqsave(&ring_lock, flags);
	n = ring_count;
	first = (ring_next + KEEP - n) % KEEP;
	for (i = 0; i < n; i++)
		copy[i] = ring[(first + i) % KEEP];
	spin_unlock_irqrestore(&ring_lock, flags);

	seq_printf(s, "afe device: %s\n", READ_ONCE(afe_dev) ? "known" : "not seen yet (start some sound)");
	for (i = 0; i < n; i++) {
		struct kept *k = &copy[i];
		int shown = min_t(int, k->size, KEEP_BYTES);

		seq_printf(s, "%llu.%03llu ", k->ns / NSEC_PER_SEC, k->ns % NSEC_PER_SEC / NSEC_PER_MSEC);
		if (k->opcode == APR_BASIC_RSP_RESULT && k->size >= 8)
			seq_printf(s, "result token %08x cmd %08x status %08x\n", k->token,
				   *(u32 *)k->data, *(u32 *)(k->data + 4));
		else {
			int at;

			seq_printf(s, "%s opcode %08x token %08x size %d: ",
				   k->opcode == ELUS_OPCODE ? "engine" : "other", k->opcode, k->token, k->size);
			for (at = 0; at < shown; at += 64)	/* %ph prints 64 bytes at most */
				seq_printf(s, "%*phN", min(64, shown - at), k->data + at);
			seq_puts(s, k->size > shown ? "...\n" : "\n");
		}
	}
	kfree(copy);
	return 0;
}
DEFINE_SHOW_ATTRIBUTE(log);

static int hex_bytes(const char *s, u8 *out, int max)
{
	int n = 0;

	while (*s) {
		while (*s == ' ' || *s == '\n' || *s == ':')
			s++;
		if (!*s)
			break;
		if (n == max || !isxdigit(s[0]) || !isxdigit(s[1]))
			return -EINVAL;
		out[n++] = hex_to_bin(s[0]) << 4 | hex_to_bin(s[1]);
		s += 2;
	}
	return n;
}

static int send(u32 opcode, const void *payload, int size)
{
	struct apr_device *adev = READ_ONCE(afe_dev);
	struct apr_pkt *pkt;
	int total = APR_HDR_SIZE + ALIGN(size, 4), ret;

	if (!adev)
		return -ENODEV;
	pkt = kzalloc(total, GFP_KERNEL);
	if (!pkt)
		return -ENOMEM;
	pkt->hdr.hdr_field = APR_HDR_FIELD(APR_MSG_TYPE_SEQ_CMD, APR_HDR_LEN(APR_HDR_SIZE), APR_PKT_VER);
	pkt->hdr.pkt_size = total;
	pkt->hdr.token = ELUS_TOKEN;
	pkt->hdr.opcode = opcode;
	memcpy(pkt->payload, payload, size);
	ret = apr_send_pkt(adev, pkt);
	kfree(pkt);
	return ret < 0 ? ret : 0;
}

static ssize_t send_write(struct file *f, const char __user *ubuf, size_t len, loff_t *off)
{
	char *line, *rest;
	u8 *buf;
	u32 a, b, c;
	int n, used, ret;

	if (len == 0 || len > 4096)
		return -EINVAL;
	line = memdup_user_nul(ubuf, len);
	if (IS_ERR(line))
		return PTR_ERR(line);
	buf = kzalloc(2048, GFP_KERNEL);
	if (!buf) {
		kfree(line);
		return -ENOMEM;
	}
	if (sscanf(line, "set %x %x %x %n", &a, &b, &c, &used) >= 3) {
		struct afe_port_cmd_set_param_v2 *cmd = (void *)buf;
		struct afe_port_param_data_v2 *pd = (void *)(cmd + 1);

		rest = line + used;
		n = hex_bytes(rest, (u8 *)(pd + 1), 2048 - sizeof(*cmd) - sizeof(*pd));
		if (n < 0) {
			ret = n;
			goto out;
		}
		cmd->port_id = a;
		cmd->payload_size = sizeof(*pd) + ALIGN(n, 4);
		pd->module_id = b;
		pd->param_id = c;
		pd->param_size = ALIGN(n, 4);
		ret = send(AFE_PORT_CMD_SET_PARAM_V2, buf, sizeof(*cmd) + cmd->payload_size);
	} else if (sscanf(line, "raw %x %n", &a, &used) >= 1) {
		n = hex_bytes(line + used, buf, 2048);
		ret = n < 0 ? n : send(a, buf, n);
	} else {
		ret = -EINVAL;
	}
out:
	kfree(buf);
	kfree(line);
	return ret ? ret : len;
}

static const struct file_operations send_fops = {
	.owner = THIS_MODULE,
	.write = send_write,
	.llseek = noop_llseek,
};

static int __init elus_init(void)
{
	int ret = register_kprobe(&probe);

	if (ret) {
		pr_err("myeos_elus: no probe on q6afe_callback (%d); is q6afe loaded?\n", ret);
		return ret;
	}
	dir = debugfs_create_dir("myeos_elus", NULL);
	debugfs_create_file("send", 0200, dir, NULL, &send_fops);
	debugfs_create_file("log", 0400, dir, NULL, &log_fops);
	return 0;
}

static void __exit elus_exit(void)
{
	debugfs_remove_recursive(dir);
	unregister_kprobe(&probe);
	if (afe_dev)
		put_device(&afe_dev->dev);
}

module_init(elus_init);
module_exit(elus_exit);
MODULE_DESCRIPTION("MyeOS: try the ultrasound proximity engine in the audio DSP");
MODULE_LICENSE("GPL");
