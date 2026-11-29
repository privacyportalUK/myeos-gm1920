// SPDX-License-Identifier: GPL-2.0
/*
 * myeos_imp_probe: bring-up helper for the IPA MHI proxy (docs/5G.md,
 * stage 5).
 *
 * On this phone the SM8150's modem and the SDX50M 5G modem are introduced to
 * each other by the phone's IPA driver. Downstream that is ipa_mhi_proxy.c:
 * the phone sends the main modem an indication on its IPA QMI service that
 * the 5G modem's MHI is ready, and the main modem answers with a request to
 * allocate the two hardware channels, carrying the rings it has set up.
 * Mainline's IPA driver has none of this.
 *
 * This module is for finding out what the main modem says, before any of the
 * real thing is written. It works beside the IPA driver the phone is running,
 * without rebuilding it:
 *
 *   - it finds that driver's QMI service through the IPA platform device;
 *   - it adds handlers for the two requests the main modem can make
 *     (allocate channels, clock vote) in front of the driver's own, logs
 *     them in full, and answers. The allocation is REFUSED, the way
 *     downstream refuses when it cannot start the channels, so that the main
 *     modem does not go on to use channels that were never set up;
 *   - it gives that service a larger receive buffer while it is loaded. The
 *     driver's own holds a few bytes, enough for the two short requests it
 *     expects; the allocation request is 263 bytes and would be cut short;
 *   - writing 1 to its "send_ready" parameter sends the ready indication.
 *
 * It reaches into another module's private structure. The offsets come from
 * the running kernel's own type information (imp-probe.sh reads them with
 * pahole and passes them in), and the module refuses to load if what it
 * finds there does not look like the IPA driver's QMI service. Unloading it
 * puts the handlers back. For test boots only.
 */

#include <linux/device.h>
#include <linux/dma-direction.h>
#include <linux/kernel.h>
#include <linux/module.h>
#include <linux/platform_device.h>
#include <linux/qrtr.h>
#include <linux/slab.h>
#include <linux/soc/qcom/qmi.h>
#include <linux/workqueue.h>

#define IPA_QMI_INDICATION_REGISTER	0x20	/* first request the driver handles */
#define IPA_QMI_MHI_CLK_VOTE		0x3b
#define IPA_QMI_MHI_READY		0x3c
#define IPA_QMI_MHI_ALLOC_CHANNEL	0x3d

#define IMP_CHANNELS_MAX	6
#define IMP_MAPPINGS_MAX	6
/* downstream allows 808 bytes for the allocation request */
#define IMP_RECV_SIZE		2048

/* Where things are in the running IPA driver; see imp-probe.sh */
static char *ipa_dev = "1e40000.ipa";
module_param(ipa_dev, charp, 0444);
static unsigned long qmi_off;
module_param(qmi_off, ulong, 0444);
MODULE_PARM_DESC(qmi_off, "offset of struct ipa_qmi in struct ipa");
static unsigned long server_off;
module_param(server_off, ulong, 0444);
MODULE_PARM_DESC(server_off, "offset of server_handle in struct ipa_qmi");
static unsigned long modem_sq_off;
module_param(modem_sq_off, ulong, 0444);
MODULE_PARM_DESC(modem_sq_off, "offset of modem_sq in struct ipa_qmi");

/* What the ready indication says */
static unsigned int ul_ch = 104, dl_ch = 105;
module_param(ul_ch, uint, 0644);
module_param(dl_ch, uint, 0644);
static unsigned int ul_er = 5, dl_er = 6;
module_param(ul_er, uint, 0644);
module_param(dl_er, uint, 0644);
/*
 * The four "doorbells" the main modem is given are mailbox registers of the
 * IPA's microcontroller, which passes each ring on to the 5G modem: IPA
 * register base 0x1e40000, mailboxes at 0x32000, row 1 (0x80 per row).
 */
static unsigned int mbox_base = 0x1e72080;
module_param(mbox_base, uint, 0644);
/* With an IOMMU between the 5G modem and memory: the windows to map into */
static bool smmu;
module_param(smmu, bool, 0644);
static unsigned long long ctl_base = 0xa0000000, ctl_size = 0x1000000;
static unsigned long long data_base = 0xa1000000, data_size = 0x1000000;
module_param(ctl_base, ullong, 0644);
module_param(ctl_size, ullong, 0644);
module_param(data_base, ullong, 0644);
module_param(data_size, ullong, 0644);
/* Where to send it, if not to the address the IPA driver has for the modem */
static int dest_node = -1, dest_port = -1;
module_param(dest_node, int, 0644);
module_param(dest_port, int, 0644);

static unsigned int alloc_requests, vote_requests;
module_param(alloc_requests, uint, 0444);
module_param(vote_requests, uint, 0444);

struct imp_ch_init_info {
	u8 ch_id;
	u8 er_id;
	u32 ch_doorbell_addr;
	u32 er_doorbell_addr;
	u32 direction_type;
};

struct imp_smmu_info {
	u64 iova_ctl_base_addr;
	u64 iova_ctl_size;
	u64 iova_data_base_addr;
	u64 iova_data_size;
};

struct imp_ready_ind {
	u32 ch_info_arr_len;
	struct imp_ch_init_info ch_info_arr[IMP_CHANNELS_MAX];
	u8 smmu_info_valid;
	struct imp_smmu_info smmu_info;
};

struct imp_mem_addr_info {
	u64 pa;
	u64 iova;
	u64 size;
};

struct imp_tr_info {
	u8 ch_id;
	u16 poll_cfg;
	u32 brst_mode_type;
	u64 ring_iova;
	u64 ring_len;
	u64 rp;
	u64 wp;
};

struct imp_er_info {
	u8 er_id;
	u32 intmod_cycles;
	u32 intmod_count;
	u32 msi_addr;
	u64 ring_iova;
	u64 ring_len;
	u64 rp;
	u64 wp;
};

struct imp_alloc_req {
	u32 tr_info_arr_len;
	struct imp_tr_info tr_info_arr[IMP_CHANNELS_MAX];
	u32 er_info_arr_len;
	struct imp_er_info er_info_arr[IMP_CHANNELS_MAX];
	u32 ctrl_addr_map_info_len;
	struct imp_mem_addr_info ctrl_addr_map_info[IMP_MAPPINGS_MAX];
	u32 data_addr_map_info_len;
	struct imp_mem_addr_info data_addr_map_info[IMP_MAPPINGS_MAX];
};

struct imp_ch_alloc_resp {
	u8 ch_id;
	u8 is_success;
};

struct imp_alloc_resp {
	struct qmi_response_type_v01 resp;
	u8 alloc_resp_arr_valid;
	u32 alloc_resp_arr_len;
	struct imp_ch_alloc_resp alloc_resp_arr[IMP_CHANNELS_MAX];
};

struct imp_clk_vote_req {
	u8 mhi_vote;
	u8 tput_value_valid;
	u32 tput_value;
	u8 clk_rate_valid;
	u32 clk_rate;
};

struct imp_clk_vote_resp {
	struct qmi_response_type_v01 resp;
};

#define IMP_EI(type, len, size, array, tlv, st, field, sub)	\
	{							\
		.data_type	= type,				\
		.elem_len	= len,				\
		.elem_size	= size,				\
		.array_type	= array,			\
		.tlv_type	= tlv,				\
		.offset		= offsetof(st, field),		\
		.ei_array	= sub,				\
	}
#define IMP_EI_END { .data_type = QMI_EOTI }

static const struct qmi_elem_info imp_ch_init_info_ei[] = {
	IMP_EI(QMI_UNSIGNED_1_BYTE, 1, sizeof(u8), NO_ARRAY, 0, struct imp_ch_init_info, ch_id, NULL),
	IMP_EI(QMI_UNSIGNED_1_BYTE, 1, sizeof(u8), NO_ARRAY, 0, struct imp_ch_init_info, er_id, NULL),
	IMP_EI(QMI_UNSIGNED_4_BYTE, 1, sizeof(u32), NO_ARRAY, 0, struct imp_ch_init_info, ch_doorbell_addr, NULL),
	IMP_EI(QMI_UNSIGNED_4_BYTE, 1, sizeof(u32), NO_ARRAY, 0, struct imp_ch_init_info, er_doorbell_addr, NULL),
	IMP_EI(QMI_UNSIGNED_4_BYTE, 1, sizeof(u32), NO_ARRAY, 0, struct imp_ch_init_info, direction_type, NULL),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_smmu_info_ei[] = {
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_smmu_info, iova_ctl_base_addr, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_smmu_info, iova_ctl_size, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_smmu_info, iova_data_base_addr, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_smmu_info, iova_data_size, NULL),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_ready_ind_ei[] = {
	IMP_EI(QMI_DATA_LEN, 1, sizeof(u8), NO_ARRAY, 0x01, struct imp_ready_ind, ch_info_arr_len, NULL),
	IMP_EI(QMI_STRUCT, IMP_CHANNELS_MAX, sizeof(struct imp_ch_init_info), VAR_LEN_ARRAY, 0x01,
	       struct imp_ready_ind, ch_info_arr, imp_ch_init_info_ei),
	IMP_EI(QMI_OPT_FLAG, 1, sizeof(u8), NO_ARRAY, 0x10, struct imp_ready_ind, smmu_info_valid, NULL),
	IMP_EI(QMI_STRUCT, 1, sizeof(struct imp_smmu_info), NO_ARRAY, 0x10,
	       struct imp_ready_ind, smmu_info, imp_smmu_info_ei),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_mem_addr_info_ei[] = {
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_mem_addr_info, pa, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_mem_addr_info, iova, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_mem_addr_info, size, NULL),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_tr_info_ei[] = {
	IMP_EI(QMI_UNSIGNED_1_BYTE, 1, sizeof(u8), NO_ARRAY, 0, struct imp_tr_info, ch_id, NULL),
	IMP_EI(QMI_UNSIGNED_2_BYTE, 1, sizeof(u16), NO_ARRAY, 0, struct imp_tr_info, poll_cfg, NULL),
	IMP_EI(QMI_SIGNED_4_BYTE_ENUM, 1, sizeof(u32), NO_ARRAY, 0, struct imp_tr_info, brst_mode_type, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_tr_info, ring_iova, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_tr_info, ring_len, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_tr_info, rp, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_tr_info, wp, NULL),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_er_info_ei[] = {
	IMP_EI(QMI_UNSIGNED_1_BYTE, 1, sizeof(u8), NO_ARRAY, 0, struct imp_er_info, er_id, NULL),
	IMP_EI(QMI_UNSIGNED_4_BYTE, 1, sizeof(u32), NO_ARRAY, 0, struct imp_er_info, intmod_cycles, NULL),
	IMP_EI(QMI_UNSIGNED_4_BYTE, 1, sizeof(u32), NO_ARRAY, 0, struct imp_er_info, intmod_count, NULL),
	IMP_EI(QMI_UNSIGNED_4_BYTE, 1, sizeof(u32), NO_ARRAY, 0, struct imp_er_info, msi_addr, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_er_info, ring_iova, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_er_info, ring_len, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_er_info, rp, NULL),
	IMP_EI(QMI_UNSIGNED_8_BYTE, 1, sizeof(u64), NO_ARRAY, 0, struct imp_er_info, wp, NULL),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_alloc_req_ei[] = {
	IMP_EI(QMI_DATA_LEN, 1, sizeof(u8), NO_ARRAY, 0x01, struct imp_alloc_req, tr_info_arr_len, NULL),
	IMP_EI(QMI_STRUCT, IMP_CHANNELS_MAX, sizeof(struct imp_tr_info), VAR_LEN_ARRAY, 0x01,
	       struct imp_alloc_req, tr_info_arr, imp_tr_info_ei),
	IMP_EI(QMI_DATA_LEN, 1, sizeof(u8), NO_ARRAY, 0x02, struct imp_alloc_req, er_info_arr_len, NULL),
	IMP_EI(QMI_STRUCT, IMP_CHANNELS_MAX, sizeof(struct imp_er_info), VAR_LEN_ARRAY, 0x02,
	       struct imp_alloc_req, er_info_arr, imp_er_info_ei),
	IMP_EI(QMI_DATA_LEN, 1, sizeof(u8), NO_ARRAY, 0x03, struct imp_alloc_req, ctrl_addr_map_info_len, NULL),
	IMP_EI(QMI_STRUCT, IMP_MAPPINGS_MAX, sizeof(struct imp_mem_addr_info), VAR_LEN_ARRAY, 0x03,
	       struct imp_alloc_req, ctrl_addr_map_info, imp_mem_addr_info_ei),
	IMP_EI(QMI_DATA_LEN, 1, sizeof(u8), NO_ARRAY, 0x04, struct imp_alloc_req, data_addr_map_info_len, NULL),
	IMP_EI(QMI_STRUCT, IMP_MAPPINGS_MAX, sizeof(struct imp_mem_addr_info), VAR_LEN_ARRAY, 0x04,
	       struct imp_alloc_req, data_addr_map_info, imp_mem_addr_info_ei),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_ch_alloc_resp_ei[] = {
	IMP_EI(QMI_UNSIGNED_1_BYTE, 1, sizeof(u8), NO_ARRAY, 0, struct imp_ch_alloc_resp, ch_id, NULL),
	IMP_EI(QMI_UNSIGNED_1_BYTE, 1, sizeof(u8), NO_ARRAY, 0, struct imp_ch_alloc_resp, is_success, NULL),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_alloc_resp_ei[] = {
	IMP_EI(QMI_STRUCT, 1, sizeof(struct qmi_response_type_v01), NO_ARRAY, 0x02,
	       struct imp_alloc_resp, resp, qmi_response_type_v01_ei),
	IMP_EI(QMI_OPT_FLAG, 1, sizeof(u8), NO_ARRAY, 0x10, struct imp_alloc_resp, alloc_resp_arr_valid, NULL),
	IMP_EI(QMI_DATA_LEN, 1, sizeof(u8), NO_ARRAY, 0x10, struct imp_alloc_resp, alloc_resp_arr_len, NULL),
	IMP_EI(QMI_STRUCT, IMP_CHANNELS_MAX, sizeof(struct imp_ch_alloc_resp), VAR_LEN_ARRAY, 0x10,
	       struct imp_alloc_resp, alloc_resp_arr, imp_ch_alloc_resp_ei),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_clk_vote_req_ei[] = {
	IMP_EI(QMI_UNSIGNED_1_BYTE, 1, sizeof(u8), NO_ARRAY, 0x01, struct imp_clk_vote_req, mhi_vote, NULL),
	IMP_EI(QMI_OPT_FLAG, 1, sizeof(u8), NO_ARRAY, 0x10, struct imp_clk_vote_req, tput_value_valid, NULL),
	IMP_EI(QMI_UNSIGNED_4_BYTE, 1, sizeof(u32), NO_ARRAY, 0x10, struct imp_clk_vote_req, tput_value, NULL),
	IMP_EI(QMI_OPT_FLAG, 1, sizeof(u8), NO_ARRAY, 0x11, struct imp_clk_vote_req, clk_rate_valid, NULL),
	IMP_EI(QMI_SIGNED_4_BYTE_ENUM, 1, sizeof(u32), NO_ARRAY, 0x11, struct imp_clk_vote_req, clk_rate, NULL),
	IMP_EI_END,
};

static const struct qmi_elem_info imp_clk_vote_resp_ei[] = {
	IMP_EI(QMI_STRUCT, 1, sizeof(struct qmi_response_type_v01), NO_ARRAY, 0x02,
	       struct imp_clk_vote_resp, resp, qmi_response_type_v01_ei),
	IMP_EI_END,
};

static struct device *imp_ipa;		/* the IPA platform device */
static struct qmi_handle *imp_qmi;	/* its QMI service */
static struct sockaddr_qrtr *imp_modem_sq;
static const struct qmi_msg_handler *imp_old_handlers;
static struct qmi_msg_handler *imp_new_handlers;
static void *imp_old_recv_buf, *imp_new_recv_buf;
static size_t imp_old_recv_size;

static void imp_alloc_channel(struct qmi_handle *qmi, struct sockaddr_qrtr *sq,
			      struct qmi_txn *txn, const void *decoded)
{
	const struct imp_alloc_req *req = decoded;
	struct imp_alloc_resp *resp;
	ssize_t ret;
	u32 i;

	alloc_requests++;
	dev_info(imp_ipa, "imp: allocate request from %u:%u: %u channels, %u event rings, %u control mappings, %u data mappings\n",
		 sq->sq_node, sq->sq_port, req->tr_info_arr_len, req->er_info_arr_len,
		 req->ctrl_addr_map_info_len, req->data_addr_map_info_len);
	for (i = 0; i < min_t(u32, req->tr_info_arr_len, IMP_CHANNELS_MAX); i++) {
		const struct imp_tr_info *tr = &req->tr_info_arr[i];

		dev_info(imp_ipa, "imp:   channel %u: ring at %#llx, %llu bytes, rp %#llx, wp %#llx, poll %u, burst mode %u\n",
			 tr->ch_id, tr->ring_iova, tr->ring_len, tr->rp, tr->wp,
			 tr->poll_cfg, tr->brst_mode_type);
	}
	for (i = 0; i < min_t(u32, req->er_info_arr_len, IMP_CHANNELS_MAX); i++) {
		const struct imp_er_info *er = &req->er_info_arr[i];

		dev_info(imp_ipa, "imp:   event ring %u: ring at %#llx, %llu bytes, rp %#llx, wp %#llx, moderation %u cycles / %u events, msi %#x\n",
			 er->er_id, er->ring_iova, er->ring_len, er->rp, er->wp,
			 er->intmod_cycles, er->intmod_count, er->msi_addr);
	}
	for (i = 0; i < min_t(u32, req->ctrl_addr_map_info_len, IMP_MAPPINGS_MAX); i++)
		dev_info(imp_ipa, "imp:   control mapping: %#llx at %#llx, %llu bytes\n",
			 req->ctrl_addr_map_info[i].pa, req->ctrl_addr_map_info[i].iova,
			 req->ctrl_addr_map_info[i].size);
	for (i = 0; i < min_t(u32, req->data_addr_map_info_len, IMP_MAPPINGS_MAX); i++)
		dev_info(imp_ipa, "imp:   data mapping: %#llx at %#llx, %llu bytes\n",
			 req->data_addr_map_info[i].pa, req->data_addr_map_info[i].iova,
			 req->data_addr_map_info[i].size);

	/*
	 * Nothing has been set up on the 5G modem, so refuse, channel by
	 * channel, with the error downstream uses when it cannot start them.
	 */
	resp = kzalloc(sizeof(*resp), GFP_KERNEL);
	if (!resp)
		return;
	resp->resp.result = QMI_RESULT_FAILURE_V01;
	resp->resp.error = QMI_ERR_INCOMPATIBLE_STATE_V01;
	resp->alloc_resp_arr_valid = 1;
	for (i = 0; i < min_t(u32, req->tr_info_arr_len, IMP_CHANNELS_MAX); i++) {
		resp->alloc_resp_arr[i].ch_id = req->tr_info_arr[i].ch_id;
		resp->alloc_resp_arr[i].is_success = 0;
	}
	resp->alloc_resp_arr_len = i;

	ret = qmi_send_response(qmi, sq, txn, IPA_QMI_MHI_ALLOC_CHANNEL, 64,
				imp_alloc_resp_ei, resp);
	dev_info(imp_ipa, "imp: allocation refused (reply: %zd)\n", ret);
	kfree(resp);
}

static void imp_clk_vote(struct qmi_handle *qmi, struct sockaddr_qrtr *sq,
			 struct qmi_txn *txn, const void *decoded)
{
	const struct imp_clk_vote_req *req = decoded;
	struct imp_clk_vote_resp resp = { };
	ssize_t ret;

	vote_requests++;
	dev_info(imp_ipa, "imp: clock vote from %u:%u: %s, throughput %s%u, rate %s%u\n",
		 sq->sq_node, sq->sq_port, req->mhi_vote ? "on" : "off",
		 req->tput_value_valid ? "" : "not given ", req->tput_value,
		 req->clk_rate_valid ? "" : "not given ", req->clk_rate);

	resp.resp.result = QMI_RESULT_SUCCESS_V01;
	ret = qmi_send_response(qmi, sq, txn, IPA_QMI_MHI_CLK_VOTE, 16,
				imp_clk_vote_resp_ei, &resp);
	dev_info(imp_ipa, "imp: vote acknowledged (reply: %zd)\n", ret);
}

static const struct qmi_msg_handler imp_handlers[] = {
	{
		.type = QMI_REQUEST,
		.msg_id = IPA_QMI_MHI_ALLOC_CHANNEL,
		.ei = imp_alloc_req_ei,
		.decoded_size = sizeof(struct imp_alloc_req),
		.fn = imp_alloc_channel,
	},
	{
		.type = QMI_REQUEST,
		.msg_id = IPA_QMI_MHI_CLK_VOTE,
		.ei = imp_clk_vote_req_ei,
		.decoded_size = sizeof(struct imp_clk_vote_req),
		.fn = imp_clk_vote,
	},
};

/*
 * The allocation request this phone's main modem sent on 29 November 2026,
 * as it came off the wire (QMI header included). Decoded at load time to
 * check the tables above against the real thing. It holds addresses in the
 * phone's memory map and nothing that identifies the phone.
 */
static const u8 imp_sample_alloc_req[] = {
	0x00, 0x05, 0x00, 0x3d, 0x00, 0x00, 0x01, 0x01, 0x4f, 0x00, 0x02, 0x68,
	0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0xbe, 0xa3, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0xbf, 0xa3, 0x00, 0x00, 0x00, 0x00, 0x08, 0x00, 0xbf, 0xa3, 0x00, 0x00,
	0x00, 0x00, 0x69, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x80, 0xbe,
	0xa3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x20, 0x00, 0xbf, 0xa3, 0x00, 0x00, 0x00, 0x00, 0x28, 0x00, 0xbf,
	0xa3, 0x00, 0x00, 0x00, 0x00, 0x02, 0x5b, 0x00, 0x02, 0x05, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xa0, 0x20, 0xe7, 0x01, 0x00, 0x40,
	0xbe, 0xa3, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x10, 0x00, 0xbf, 0xa3, 0x00, 0x00, 0x00, 0x00, 0x18, 0x00,
	0xbf, 0xa3, 0x00, 0x00, 0x00, 0x00, 0x06, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x00, 0xa4, 0x20, 0xe7, 0x01, 0x00, 0xc0, 0xbe, 0xa3, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x30,
	0x00, 0xbf, 0xa3, 0x00, 0x00, 0x00, 0x00, 0x38, 0x00, 0xbf, 0xa3, 0x00,
	0x00, 0x00, 0x00, 0x03, 0x31, 0x00, 0x02, 0x00, 0x00, 0xbe, 0xa3, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x20, 0xe7, 0x01, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x10, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x19, 0x00, 0x01, 0x00,
	0x00, 0x00, 0xa0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
	0x00, 0x00, 0x00, 0x00, 0x00, 0xc0, 0x03, 0x00, 0x00, 0x00, 0x00,
};

static int imp_selftest(void)
{
	struct imp_alloc_req *req;
	int ret;

	req = kzalloc(sizeof(*req), GFP_KERNEL);
	if (!req)
		return -ENOMEM;

	ret = qmi_decode_message(imp_sample_alloc_req, sizeof(imp_sample_alloc_req),
				 imp_alloc_req_ei, req);
	if (ret < 0) {
		pr_err("imp: self-test: the sample request does not decode: %d\n", ret);
		goto out;
	}

	ret = -EILSEQ;
	if (req->tr_info_arr_len != 2 || req->er_info_arr_len != 2 ||
	    req->ctrl_addr_map_info_len != 2 || req->data_addr_map_info_len != 1 ||
	    req->tr_info_arr[0].ch_id != 104 || req->tr_info_arr[0].ring_iova != 0xa3be0000 ||
	    req->tr_info_arr[0].ring_len != 0x4000 || req->tr_info_arr[0].wp != 0xa3bf0008 ||
	    req->tr_info_arr[1].ch_id != 105 || req->tr_info_arr[1].rp != 0xa3bf0020 ||
	    req->er_info_arr[0].er_id != 5 || req->er_info_arr[0].msi_addr != 0x1e720a0 ||
	    req->er_info_arr[1].ring_iova != 0xa3bec000 || req->er_info_arr[1].wp != 0xa3bf0038 ||
	    req->ctrl_addr_map_info[1].pa != 0x1e72000 || req->ctrl_addr_map_info[1].size != 0x1000 ||
	    req->data_addr_map_info[0].pa != 0xa0000000 || req->data_addr_map_info[0].size != 0x3c00000) {
		pr_err("imp: self-test: sample request decoded wrongly: %u/%u/%u/%u entries, channel %u ring %#llx len %#llx wp %#llx, event ring %u msi %#x\n",
		       req->tr_info_arr_len, req->er_info_arr_len,
		       req->ctrl_addr_map_info_len, req->data_addr_map_info_len,
		       req->tr_info_arr[0].ch_id, req->tr_info_arr[0].ring_iova,
		       req->tr_info_arr[0].ring_len, req->tr_info_arr[0].wp,
		       req->er_info_arr[0].er_id, req->er_info_arr[0].msi_addr);
		goto out;
	}
	ret = 0;
out:
	kfree(req);
	return ret;
}

static int imp_send_ready(const char *val, const struct kernel_param *kp)
{
	struct sockaddr_qrtr sq;
	struct imp_ready_ind *ind;
	ssize_t ret;

	if (!imp_qmi)
		return -ENODEV;

	sq = *imp_modem_sq;
	if (dest_node >= 0)
		sq.sq_node = dest_node;
	if (dest_port >= 0)
		sq.sq_port = dest_port;
	if (sq.sq_family != AF_QIPCRTR) {
		dev_err(imp_ipa, "imp: the IPA driver has no address for the modem yet\n");
		return -ENOTCONN;
	}

	ind = kzalloc(sizeof(*ind), GFP_KERNEL);
	if (!ind)
		return -ENOMEM;

	/* as downstream: mailboxes 0 and 1 for the first pair, 2 and 3 for the second */
	ind->ch_info_arr[0].ch_id = ul_ch;
	ind->ch_info_arr[0].er_id = ul_er;
	ind->ch_info_arr[0].ch_doorbell_addr = mbox_base;
	ind->ch_info_arr[0].er_doorbell_addr = mbox_base + 4;
	ind->ch_info_arr[0].direction_type = DMA_TO_DEVICE;
	ind->ch_info_arr[1].ch_id = dl_ch;
	ind->ch_info_arr[1].er_id = dl_er;
	ind->ch_info_arr[1].ch_doorbell_addr = mbox_base + 8;
	ind->ch_info_arr[1].er_doorbell_addr = mbox_base + 12;
	ind->ch_info_arr[1].direction_type = DMA_FROM_DEVICE;
	ind->ch_info_arr_len = 2;
	if (smmu) {
		ind->smmu_info_valid = 1;
		ind->smmu_info.iova_ctl_base_addr = ctl_base;
		ind->smmu_info.iova_ctl_size = ctl_size;
		ind->smmu_info.iova_data_base_addr = data_base;
		ind->smmu_info.iova_data_size = data_size;
	}

	ret = qmi_send_indication(imp_qmi, &sq, IPA_QMI_MHI_READY, 128,
				  imp_ready_ind_ei, ind);
	dev_info(imp_ipa, "imp: ready indication to %u:%u: channels %u and %u, event rings %u and %u, doorbells from %#x, %s (sent: %zd)\n",
		 sq.sq_node, sq.sq_port, ul_ch, dl_ch, ul_er, dl_er, mbox_base,
		 smmu ? "with IOMMU windows" : "no IOMMU windows", ret);
	kfree(ind);

	return ret < 0 ? ret : 0;
}

static const struct kernel_param_ops imp_send_ready_ops = {
	.set = imp_send_ready,
};
module_param_cb(send_ready, &imp_send_ready_ops, NULL, 0200);
MODULE_PARM_DESC(send_ready, "write anything to send the ready indication to the main modem");

static int __init imp_probe_init(void)
{
	const struct qmi_msg_handler *old;
	struct qmi_handle *qmi;
	struct device *dev;
	void *ipa;
	int n, ret;

	ret = imp_selftest();
	if (ret)
		return ret;

	if (!qmi_off || !server_off || !modem_sq_off) {
		pr_err("imp: offsets not given; load this with imp-probe.sh\n");
		return -EINVAL;
	}

	dev = bus_find_device_by_name(&platform_bus_type, NULL, ipa_dev);
	if (!dev) {
		pr_err("imp: no platform device %s\n", ipa_dev);
		return -ENODEV;
	}

	ret = -ENODEV;
	device_lock(dev);
	if (!dev->driver || strcmp(dev->driver->name, "ipa")) {
		dev_err(dev, "imp: not bound to the IPA driver\n");
		goto err_unlock;
	}
	ipa = dev_get_drvdata(dev);
	if (!ipa)
		goto err_unlock;

	qmi = ipa + qmi_off + server_off;
	old = READ_ONCE(qmi->handlers);

	/* Is this really the IPA driver's QMI service? */
	ret = -EINVAL;
	if (qmi->sq.sq_family != AF_QIPCRTR || !qmi->wq || !old ||
	    old[0].type != QMI_REQUEST ||
	    old[0].msg_id != IPA_QMI_INDICATION_REGISTER || !old[0].fn) {
		dev_err(dev, "imp: what is at the given offsets is not the IPA QMI service; not touching it\n");
		goto err_unlock;
	}
	for (n = 0; old[n].fn; n++) {
		if (n > 16)
			goto err_unlock;
	}

	/* Keep the IPA driver's module in place while its table is borrowed */
	if (!try_module_get(dev->driver->owner)) {
		ret = -ENODEV;
		goto err_unlock;
	}

	imp_new_handlers = kcalloc(n + ARRAY_SIZE(imp_handlers) + 1,
				   sizeof(*imp_new_handlers), GFP_KERNEL);
	if (!imp_new_handlers) {
		ret = -ENOMEM;
		goto err_module;
	}
	memcpy(imp_new_handlers, old, n * sizeof(*old));
	memcpy(imp_new_handlers + n, imp_handlers, sizeof(imp_handlers));

	imp_new_recv_buf = kzalloc(IMP_RECV_SIZE, GFP_KERNEL);
	if (!imp_new_recv_buf) {
		kfree(imp_new_handlers);
		ret = -ENOMEM;
		goto err_module;
	}

	imp_ipa = dev;
	imp_modem_sq = ipa + qmi_off + modem_sq_off;
	imp_old_handlers = old;
	imp_qmi = qmi;

	/*
	 * The service's worker reads the buffer and its size one after the
	 * other, without a lock this module could take. Buffer first, then
	 * size: whatever pair it picks up, the size never exceeds the buffer.
	 */
	imp_old_recv_buf = qmi->recv_buf;
	imp_old_recv_size = qmi->recv_buf_size;
	flush_workqueue(qmi->wq);
	WRITE_ONCE(qmi->recv_buf, imp_new_recv_buf);
	WRITE_ONCE(qmi->recv_buf_size, IMP_RECV_SIZE);
	WRITE_ONCE(qmi->handlers, imp_new_handlers);
	device_unlock(dev);

	dev_info(dev, "imp: watching the IPA QMI service at %u:%u (%d handlers of its own, receive buffer %zu -> %u bytes); it knows the modem as %u:%u\n",
		 qmi->sq.sq_node, qmi->sq.sq_port, n, imp_old_recv_size,
		 IMP_RECV_SIZE, imp_modem_sq->sq_node, imp_modem_sq->sq_port);
	return 0;

err_module:
	module_put(dev->driver->owner);
err_unlock:
	device_unlock(dev);
	put_device(dev);
	return ret;
}

static void __exit imp_probe_exit(void)
{
	struct module *owner = NULL;

	device_lock(imp_ipa);
	WRITE_ONCE(imp_qmi->handlers, imp_old_handlers);
	/* size first, then buffer: the reverse of loading */
	WRITE_ONCE(imp_qmi->recv_buf_size, imp_old_recv_size);
	WRITE_ONCE(imp_qmi->recv_buf, imp_old_recv_buf);
	flush_workqueue(imp_qmi->wq);
	if (imp_ipa->driver)
		owner = imp_ipa->driver->owner;
	device_unlock(imp_ipa);

	dev_info(imp_ipa, "imp: handlers put back (%u allocate requests, %u clock votes seen)\n",
		 alloc_requests, vote_requests);
	imp_qmi = NULL;
	kfree(imp_new_handlers);
	kfree(imp_new_recv_buf);
	if (owner)
		module_put(owner);
	put_device(imp_ipa);
}

module_init(imp_probe_init);
module_exit(imp_probe_exit);

MODULE_DESCRIPTION("Bring-up helper for the IPA MHI proxy (MyeOS, SDX50M)");
MODULE_LICENSE("GPL");
