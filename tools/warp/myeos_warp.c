// SPDX-License-Identifier: GPL-2.0-only
/*
 * Warp Charge 30 for the OnePlus 7 Pro 5G (GM1920) on a mainline kernel.
 *
 * The phone has a fast-charge microcontroller (an STM8S; OnePlus's device
 * tree calls it "microchip,oneplus_fastchg") that talks to a Warp adapter
 * over the USB data lines and, once the adapter agrees, charges the battery
 * at up to 5 V 6 A over a path of its own. It sets the current itself. The
 * application processor's part, done here:
 *
 *  - connect the USB data lines to the MCU (GPIOs 94 and 59) and restart it
 *    (GPIO 10) when a dedicated charger is plugged in and the battery is in
 *    a state to take it;
 *  - answer the MCU's messages over a two-wire link the AP clocks (GPIO 92
 *    clock, GPIO 93 data): 7 bits from the MCU, 3 bits back, 20 ms a bit;
 *  - keep off the I2C bus the MCU shares with the battery gauge, except
 *    when the MCU says it may be used;
 *  - stop the PMIC charging the battery itself while the MCU does;
 *  - end the session, and give the data lines back to the PMIC, whenever
 *    anything is out of order.
 *
 * The protocol follows OnePlus's own Android kernels (oneplus_fastchg.c in
 * SM8150_Q, and the OPPO VOOC driver in sm8150_s_12.1_op7pro); see
 * docs/WARP.md. The MCU's firmware is in its own flash and is never touched,
 * and an adapter's firmware is never updated.
 *
 * Nothing happens until "enable" is set. The MCU sets the current itself;
 * with "limit" set the AP asks it for less, which OnePlus 7 Pro firmware
 * understands but Android itself never asks for on this phone.
 *
 * Built out of tree on the phone:  make KDIR=/home/user/kbuild/linux-7.4-rc1
 */

#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/gpio/driver.h>
#include <linux/gpio/machine.h>
#include <linux/i2c.h>
#include <linux/jiffies.h>
#include <linux/kthread.h>
#include <linux/module.h>
#include <linux/power_supply.h>
#include <linux/regmap.h>
#include <linux/timer.h>
#include <linux/wait.h>

#define TLMM_LABEL		"3100000.pinctrl"
#define GPIO_MCU_RESET		10	/* high holds the MCU in reset */
#define GPIO_USB_SW1		94	/* high: USB data lines to the MCU */
#define GPIO_USB_SW2		59
#define GPIO_AP_CLK		92	/* driven by the AP, idles high */
#define GPIO_AP_DATA		93	/* both ways; the MCU raises it to talk */

#define CHARGER_NAME		"pm8150b-charger"
#define GAUGE_NAME		"bq27411-0"
/* PM8150B charger peripheral at 0x1000: battery charging on/off */
#define SMB_CHARGING_ENABLE_CMD	0x1042
#define SMB_CHARGING_ENABLE_BIT	BIT(0)
/* and its USB input at 0x1300: what Android sets for a session
 * (op_set_collapse_fet() in OnePlus's smb5-lib.c), put back after it */
#define SMB_USBIN_LOAD_CFG		0x1365	/* bits 1:0 set */
#define SMB_USBIN_AICL_OPTIONS_CFG	0x1380	/* collapse response on, periodic AICL off */
#define SMB_USBIN_5V_AICL_THRESHOLD	0x1381	/* bits 1:0 set */
#define SMB_USBIN_CONT_AICL_THRESHOLD	0x1384	/* bits 1:0 set */
#define SUSPEND_ON_COLLAPSE_USBIN	BIT(7)
#define AICL_PERIODIC_RERUN		BIT(4)
#define HV_COLLAPSE_RESPONSE		BIT(1)
#define LV_COLLAPSE_RESPONSE		BIT(0)
#define SESSION_ICL_UA			1200000	/* Android's input limit for a session */

/* Messages from the MCU: 7 bits, always starting 101 */
#define MSG_FAST_PRESENT	0x52	/* a Warp adapter answered */
#define MSG_LOW_TEMP_FULL	0x53
#define MSG_FAST_ABSENT		0x54
#define MSG_DATA_UNKNOWN	0x55
#define MSG_FIRMWARE_UPDATE	0x56	/* then its firmware version, then the adapter's */
#define MSG_ALLOW_READING_IIC	0x58	/* the AP may use the gauge's bus now */
#define MSG_BAD_CONNECTED	0x59
#define MSG_NORMAL_TEMP_FULL	0x5a
#define MSG_ADAPTER_FW_UPDATE	0x5b
#define MSG_TEMP_OVER		0x5c	/* battery too hot or cold for it */
#define MSG_BTB_TEMP_OVER	0x5d	/* connector too hot */
#define MSG_ADAPTER_MODEL	0x5e	/* then the adapter's id */

/* Replies: two bits, then one for the gauge type (1: bq27411) */
#define REPLY_ALLOW		0x2
#define REPLY_LIMIT		0x1	/* also "same firmware, no update" */
#define GAUGE_TYPE_BIT		1

/* Battery limits, tenths of a degree, percent, microvolts */
#define TEMP_START_MIN		125
#define TEMP_START_MAX		430
#define TEMP_RUN_MIN		120
#define TEMP_RUN_MAX		430
#define SOC_START_MAX		85
#define VOLT_START_MAX		4400000
#define VOLT_RUN_MAX		4450000

#define PRESENT_WAIT_MS		10000	/* for the adapter to answer */
#define WATCHDOG_MS		15000	/* longest silence from the MCU in a session */
#define GUARD_MS		5000	/* the thread must look at the link this often */
#define SETTLE_MS		2500	/* after plugging in, for charger detection */
/* The PMIC's "online" drops for moments while the MCU and the adapter set
 * up (Android ignores the PMIC then, and goes by VBUS): only this long a
 * gap is an unplug */
#define UNPLUG_MS		1500
#define REPLUG_MS		3000	/* off this long clears the hold */

static bool enable;
module_param(enable, bool, 0644);
MODULE_PARM_DESC(enable, "Try Warp charging when a dedicated charger is plugged in");

static bool limit;
module_param(limit, bool, 0644);
MODULE_PARM_DESC(limit, "Ask the MCU to limit the current");

static char state[96] = "loaded";
module_param_string(state, state, sizeof(state), 0444);
MODULE_PARM_DESC(state, "What it is doing, or why it stopped");

static unsigned int sessions, messages;
module_param(sessions, uint, 0444);
module_param(messages, uint, 0444);

/* The battery level in tenths of a percent: the gauge's remaining capacity
 * over its full capacity, the two its own percentage is worked out from.
 * Read every few seconds, and in each gauge window during a session. */
static unsigned int soc_tenths;
module_param(soc_tenths, uint, 0444);
MODULE_PARM_DESC(soc_tenths, "Battery level in tenths of a percent");

#define GAUGE_REMAINING_CAPACITY	0x0c	/* mAh */
#define GAUGE_FULL_CHARGE_CAPACITY	0x0e	/* mAh */
#define SOC_EVERY_S			5

enum warp_state { IDLE, WAITING, ACTIVE };
enum warp_expect { EXPECT_MSG, EXPECT_MCU_FW, EXPECT_ADAPTER_FW, EXPECT_ADAPTER_ID };

struct reading {
	int temp;	/* tenths of a degree */
	int uv;
	int ua;
	int soc;
};

static struct {
	struct gpio_device *gdev;
	struct gpio_desc *rst, *sw1, *sw2, *clk, *dat;
	struct power_supply *chg, *gauge;
	struct i2c_adapter *bus;
	struct i2c_client *gauge_client;
	struct regmap *pmic;
	struct task_struct *thread;
	wait_queue_head_t wq;
	struct notifier_block nb;
	struct timer_list guard;
	bool kick;
	bool guard_fired;

	enum warp_state st;
	enum warp_expect expect;
	bool bus_locked;
	bool pmic_off;
	bool latched;		/* no more tries until unplugged */
	bool online;
	unsigned long online_since, offline_since, started, last_msg;
	unsigned int session_msgs, garbled, dropouts;
	/* PMIC settings changed for the session, to put back */
	bool pmic_set;
	unsigned int saved[4];
	int saved_icl;
} w;

static const unsigned int pmic_regs[4] = {
	SMB_USBIN_LOAD_CFG, SMB_USBIN_AICL_OPTIONS_CFG,
	SMB_USBIN_5V_AICL_THRESHOLD, SMB_USBIN_CONT_AICL_THRESHOLD,
};

static void set_state(const char *s)
{
	strscpy(state, s, sizeof(state));
}

static int prop(struct power_supply *psy, enum power_supply_property p, int *val)
{
	union power_supply_propval v;
	int ret = power_supply_get_property(psy, p, &v);

	if (!ret)
		*val = v.intval;
	return ret;
}

static int read_gauge(struct reading *r)
{
	if (prop(w.gauge, POWER_SUPPLY_PROP_TEMP, &r->temp) ||
	    prop(w.gauge, POWER_SUPPLY_PROP_VOLTAGE_NOW, &r->uv) ||
	    prop(w.gauge, POWER_SUPPLY_PROP_CURRENT_NOW, &r->ua) ||
	    prop(w.gauge, POWER_SUPPLY_PROP_CAPACITY, &r->soc))
		return -EIO;
	return 0;
}

/* Only while nothing else may be using the bus for the MCU */
static void read_soc(void)
{
	int rc = i2c_smbus_read_word_data(w.gauge_client, GAUGE_REMAINING_CAPACITY);
	int fcc = i2c_smbus_read_word_data(w.gauge_client, GAUGE_FULL_CHARGE_CAPACITY);

	if (rc < 0 || fcc <= 0 || rc > fcc + fcc / 10)
		return;
	WRITE_ONCE(soc_tenths, min(1000, (rc * 1000 + fcc / 2) / fcc));
}

static bool charger_online(void)
{
	int v = 0;

	return !prop(w.chg, POWER_SUPPLY_PROP_ONLINE, &v) && v;
}

/* While the MCU may be using the gauge's bus, nothing else on the AP may */
static void bus_lock(void)
{
	if (!w.bus_locked) {
		i2c_lock_bus(w.bus, I2C_LOCK_ROOT_ADAPTER);
		w.bus_locked = true;
	}
}

static void bus_unlock(void)
{
	if (w.bus_locked) {
		i2c_unlock_bus(w.bus, I2C_LOCK_ROOT_ADAPTER);
		w.bus_locked = false;
	}
}

static int pmic_charging(bool on)
{
	int ret = regmap_update_bits(w.pmic, SMB_CHARGING_ENABLE_CMD,
				     SMB_CHARGING_ENABLE_BIT,
				     on ? SMB_CHARGING_ENABLE_BIT : 0);

	if (ret)
		pr_err("warp: could not turn PMIC charging %s: %d\n", on ? "on" : "off", ret);
	else
		w.pmic_off = !on;
	return ret;
}

/* The PMIC's input as Android sets it for a session */
static int pmic_session(bool on)
{
	union power_supply_propval v;
	int i, ret = 0;

	if (on && !w.pmic_set) {
		for (i = 0; i < ARRAY_SIZE(pmic_regs); i++) {
			ret = regmap_read(w.pmic, pmic_regs[i], &w.saved[i]);
			if (ret)
				return ret;
		}
		if (prop(w.chg, POWER_SUPPLY_PROP_CURRENT_MAX, &w.saved_icl))
			w.saved_icl = -1;
		w.pmic_set = true;
		ret |= regmap_update_bits(w.pmic, SMB_USBIN_5V_AICL_THRESHOLD, 0x3, 0x3);
		ret |= regmap_update_bits(w.pmic, SMB_USBIN_CONT_AICL_THRESHOLD, 0x3, 0x3);
		ret |= regmap_update_bits(w.pmic, SMB_USBIN_AICL_OPTIONS_CFG,
				SUSPEND_ON_COLLAPSE_USBIN | HV_COLLAPSE_RESPONSE |
				LV_COLLAPSE_RESPONSE | AICL_PERIODIC_RERUN,
				SUSPEND_ON_COLLAPSE_USBIN | HV_COLLAPSE_RESPONSE |
				LV_COLLAPSE_RESPONSE);
		ret |= regmap_update_bits(w.pmic, SMB_USBIN_LOAD_CFG, 0x3, 0x3);
		v.intval = SESSION_ICL_UA;
		ret |= power_supply_set_property(w.chg, POWER_SUPPLY_PROP_CURRENT_MAX, &v);
		pr_info("warp: PMIC input set for the session (was %#x %#x %#x %#x, %d uA)\n",
			w.saved[0], w.saved[1], w.saved[2], w.saved[3], w.saved_icl);
	} else if (!on && w.pmic_set) {
		for (i = 0; i < ARRAY_SIZE(pmic_regs); i++)
			ret |= regmap_write(w.pmic, pmic_regs[i], w.saved[i]);
		if (w.saved_icl > 0) {
			v.intval = w.saved_icl;
			ret |= power_supply_set_property(w.chg, POWER_SUPPLY_PROP_CURRENT_MAX, &v);
		}
		w.pmic_set = false;
		pr_info("warp: PMIC input put back\n");
	}
	if (ret)
		pr_err("warp: PMIC input settings: %d\n", ret);
	return ret;
}

/* Fires if the thread stops tending a session: cut the MCU off */
static void guard_fire(struct timer_list *t)
{
	gpiod_set_value(w.sw1, 0);
	gpiod_set_value(w.sw2, 0);
	gpiod_set_value(w.rst, 1);
	WRITE_ONCE(w.guard_fired, true);
	pr_err("warp: guard fired: the link was not tended for %d ms, MCU cut off\n", GUARD_MS);
}

static void feed_guard(void)
{
	mod_timer(&w.guard, jiffies + msecs_to_jiffies(GUARD_MS));
}

/* One bit of the link: clock low 1 ms, high 19 ms */
static void clock_bit(void)
{
	gpiod_set_value_cansleep(w.clk, 0);
	usleep_range(1000, 1100);
	gpiod_set_value_cansleep(w.clk, 1);
	usleep_range(19000, 19100);
}

/* 7 bits, most significant first. -EPROTO if it does not start 101. */
static int read_msg(bool check_prefix)
{
	int i, data = 0;

	for (i = 0; i < 7; i++) {
		clock_bit();
		data |= gpiod_get_value_cansleep(w.dat) << (6 - i);
		if (check_prefix && i == 2 && (data >> 4) != 0x5)
			return -EPROTO;
	}
	return data;
}

/* 3 bits back, then the link is made ready for the next message */
static void reply(int r)
{
	int bits[3] = { (r >> 1) & 1, r & 1, GAUGE_TYPE_BIT };
	int i;

	usleep_range(2000, 2100);
	gpiod_direction_output(w.dat, bits[0]);
	for (i = 0; i < 3; i++) {
		gpiod_set_value_cansleep(w.dat, bits[i]);
		clock_bit();
	}
	gpiod_direction_input(w.dat);
	gpiod_set_value_cansleep(w.clk, 0);
	msleep(10);
	gpiod_set_value_cansleep(w.clk, 1);
}

static void end_session(const char *why, bool latch)
{
	gpiod_set_value_cansleep(w.sw1, 0);
	gpiod_set_value_cansleep(w.sw2, 0);
	/* Left running and disconnected, as Android leaves it */
	gpiod_set_value_cansleep(w.rst, 0);
	gpiod_direction_input(w.dat);
	gpiod_set_value_cansleep(w.clk, 1);
	timer_delete_sync(&w.guard);
	bus_unlock();
	if (w.pmic_off)
		pmic_charging(true);
	pmic_session(false);

	if (w.st != IDLE)
		pr_info("warp: session ended: %s (%u messages, %u charger dropouts, %u s)\n", why,
			w.session_msgs, w.dropouts, jiffies_to_msecs(jiffies - w.started) / 1000);
	w.st = IDLE;
	w.latched |= latch;
	w.guard_fired = false;
	set_state(why);
}

static const char *may_start(const struct reading *r)
{
	int type = 0;

	if (prop(w.chg, POWER_SUPPLY_PROP_USB_TYPE, &type) || type != POWER_SUPPLY_USB_TYPE_DCP)
		return "charger is not a dedicated one";
	if (r->temp < TEMP_START_MIN || r->temp > TEMP_START_MAX)
		return "battery temperature outside 12.5 to 43.0 C";
	if (r->soc > SOC_START_MAX)
		return "battery above 85 %";
	if (r->uv > VOLT_START_MAX)
		return "battery above 4.40 V";
	return NULL;
}

static const char *may_go_on(const struct reading *r)
{
	if (r->temp < TEMP_RUN_MIN || r->temp > TEMP_RUN_MAX)
		return "battery temperature left 12.0 to 43.0 C";
	if (r->uv > VOLT_RUN_MAX)
		return "battery above 4.45 V";
	return NULL;
}

static void start_session(const struct reading *r)
{
	pr_info("warp: starting: battery %d.%d C, %d mV, %d %%\n",
		r->temp / 10, abs(r->temp % 10), r->uv / 1000, r->soc);

	/* MCU in reset, data lines to it, then out of reset with the clock
	 * high, which starts its application rather than its boot loader */
	gpiod_set_value_cansleep(w.clk, 1);
	gpiod_set_value_cansleep(w.rst, 1);
	msleep(10);
	gpiod_set_value_cansleep(w.sw1, 1);
	gpiod_set_value_cansleep(w.sw2, 1);
	msleep(10);
	gpiod_set_value_cansleep(w.rst, 0);

	w.st = WAITING;
	w.expect = EXPECT_MSG;
	w.started = w.last_msg = jiffies;
	w.session_msgs = 0;
	w.garbled = 0;
	w.dropouts = 0;
	w.offline_since = 0;
	feed_guard();
	set_state("waiting for the adapter");
}

static void handle_message(void)
{
	struct reading r;
	const char *why;
	int msg = read_msg(w.expect == EXPECT_MSG);

	w.last_msg = jiffies;
	messages++;
	w.session_msgs++;

	if (msg < 0) {
		pr_warn("warp: garbled message\n");
		if (++w.garbled >= 3)
			end_session("garbled messages from the MCU", true);
		return;
	}

	switch (w.expect) {
	case EXPECT_MCU_FW:
		pr_info("warp: MCU firmware %#04x\n", msg);
		reply(REPLY_LIMIT);	/* same version: no update */
		w.expect = EXPECT_ADAPTER_FW;
		return;
	case EXPECT_ADAPTER_FW:
		pr_info("warp: adapter firmware %#04x\n", msg);
		reply(REPLY_LIMIT);	/* adapters are never updated */
		w.expect = EXPECT_MSG;
		return;
	case EXPECT_ADAPTER_ID:
		pr_info("warp: adapter id %#04x\n", msg);
		w.expect = EXPECT_MSG;
		if (msg == 0x0f || msg == 0x1f || msg == 0x3f || msg == 0x7f) {
			end_session("adapter id is an error code", true);
			return;
		}
		reply(REPLY_ALLOW);
		return;
	case EXPECT_MSG:
		break;
	}

	pr_info("warp: MCU says %#04x (charger %s)\n", msg,
		charger_online() ? "online" : "OFFLINE");
	switch (msg) {
	case MSG_FAST_PRESENT:
		if (read_gauge(&r)) {
			end_session("could not read the battery", true);
			return;
		}
		why = may_start(&r);
		if (why) {
			end_session(why, true);
			return;
		}
		if (pmic_session(true)) {
			end_session("could not set the PMIC input", true);
			return;
		}
		bus_lock();
		w.st = ACTIVE;
		sessions++;
		reply(REPLY_ALLOW);
		set_state(limit ? "Warp charging (limited)" : "Warp charging");
		return;

	case MSG_FIRMWARE_UPDATE:
		reply(REPLY_ALLOW);
		w.expect = EXPECT_MCU_FW;
		return;

	case MSG_ALLOW_READING_IIC:
		bus_unlock();
		if (read_gauge(&r)) {
			end_session("could not read the battery", true);
			return;
		}
		read_soc();
		pr_info("warp: battery %d.%d C, %d mV, %d mA, %d %% (%u.%u)\n",
			r.temp / 10, abs(r.temp % 10), r.uv / 1000, r.ua / 1000, r.soc,
			soc_tenths / 10, soc_tenths % 10);
		why = may_go_on(&r);
		if (why) {
			end_session(why, true);
			return;
		}
		if (!w.pmic_off && pmic_charging(false)) {
			end_session("could not stop the PMIC charging", true);
			return;
		}
		if (w.st == ACTIVE)
			bus_lock();
		reply(limit ? REPLY_LIMIT : REPLY_ALLOW);
		return;

	case MSG_LOW_TEMP_FULL:
	case MSG_NORMAL_TEMP_FULL:
		reply(REPLY_ALLOW);
		end_session("battery full for Warp; normal charging goes on", true);
		return;

	case MSG_FAST_ABSENT:
		reply(REPLY_ALLOW);
		end_session("adapter gone", true);
		return;

	case MSG_DATA_UNKNOWN:
	case MSG_BAD_CONNECTED:
		reply(REPLY_ALLOW);
		end_session("MCU: bad connection", true);
		return;

	case MSG_TEMP_OVER:
		reply(REPLY_ALLOW);
		end_session("MCU: battery temperature", true);
		return;

	case MSG_BTB_TEMP_OVER:
		reply(REPLY_ALLOW);
		end_session("MCU: connector temperature", true);
		return;

	case MSG_ADAPTER_FW_UPDATE:
		end_session("adapter asked for a firmware update; not done", true);
		return;

	case MSG_ADAPTER_MODEL:
		reply(REPLY_ALLOW);
		w.expect = EXPECT_ADAPTER_ID;
		return;

	default:
		end_session("unknown message from the MCU", true);
		return;
	}
}

static void idle_step(void)
{
	static unsigned int ticks;
	struct reading r;
	const char *why;
	bool online = charger_online();

	if (ticks++ % SOC_EVERY_S == 0)
		read_soc();

	if (online != w.online) {
		w.online = online;
		w.online_since = jiffies;
		if (!online)
			set_state(enable ? "no charger" : "off");
	}
	if (!online) {
		if (w.latched && time_after(jiffies, w.online_since + msecs_to_jiffies(REPLUG_MS)))
			w.latched = false;
		return;
	}
	if (w.latched || !READ_ONCE(enable))
		return;
	if (time_before(jiffies, w.online_since + msecs_to_jiffies(SETTLE_MS)))
		return;
	if (read_gauge(&r))
		return;
	why = may_start(&r);
	if (why) {
		set_state(why);
		return;
	}
	start_session(&r);
}

static int warp_thread(void *unused)
{
	unsigned int n = 0;
	int prev = 0, v;

	while (!kthread_should_stop()) {
		if (w.st == IDLE) {
			wait_event_interruptible_timeout(w.wq, READ_ONCE(w.kick) ||
							 kthread_should_stop(), HZ);
			WRITE_ONCE(w.kick, false);
			if (kthread_should_stop())
				break;
			idle_step();
			prev = w.st == IDLE ? 0 : gpiod_get_value_cansleep(w.dat);
			continue;
		}

		usleep_range(1500, 2500);
		feed_guard();

		if (READ_ONCE(w.guard_fired)) {
			end_session("guard fired", true);
			continue;
		}
		if (!READ_ONCE(enable)) {
			end_session("switched off", false);
			continue;
		}
		if (READ_ONCE(w.kick) || ++n % 50 == 0) {
			WRITE_ONCE(w.kick, false);
			if (charger_online()) {
				if (w.offline_since) {
					pr_info("warp: charger back after %u ms\n",
						jiffies_to_msecs(jiffies - w.offline_since));
					w.offline_since = 0;
				}
			} else if (!w.offline_since) {
				w.offline_since = jiffies ?: 1;
				w.dropouts++;
				pr_info("warp: charger reads offline\n");
			} else if (time_after(jiffies, w.offline_since + msecs_to_jiffies(UNPLUG_MS))) {
				end_session("unplugged", false);
				w.online = false;
				w.online_since = jiffies;
				continue;
			}
		}
		if (w.st == WAITING && time_after(jiffies, w.started + msecs_to_jiffies(PRESENT_WAIT_MS))) {
			end_session("no Warp adapter answered", true);
			continue;
		}
		if (w.st == ACTIVE && time_after(jiffies, w.last_msg + msecs_to_jiffies(WATCHDOG_MS))) {
			end_session("the MCU went quiet", true);
			continue;
		}

		/* The MCU raises the data line to start a message */
		v = gpiod_get_value_cansleep(w.dat);
		if (v && !prev) {
			usleep_range(2000, 2100);
			if (gpiod_get_value_cansleep(w.dat))
				handle_message();
			v = w.st == IDLE ? 0 : gpiod_get_value_cansleep(w.dat);
		}
		prev = v;
	}

	end_session("unloaded", false);
	return 0;
}

static int psy_changed(struct notifier_block *nb, unsigned long event, void *data)
{
	if (event == PSY_EVENT_PROP_CHANGED && data == w.chg) {
		WRITE_ONCE(w.kick, true);
		wake_up(&w.wq);
	}
	return NOTIFY_OK;
}

static struct gpio_desc *line(unsigned int hw, const char *name, enum gpiod_flags flags)
{
	struct gpio_chip *gc = gpio_device_get_chip(w.gdev);

	return gpiochip_request_own_desc(gc, hw, name, GPIO_LOOKUP_FLAGS_DEFAULT, flags);
}

static void free_lines(void)
{
	struct gpio_desc **d[] = { &w.rst, &w.sw1, &w.sw2, &w.clk, &w.dat };
	int i;

	for (i = 0; i < ARRAY_SIZE(d); i++) {
		if (!IS_ERR_OR_NULL(*d[i]))
			gpiochip_free_own_desc(*d[i]);
		*d[i] = NULL;
	}
}

static void put_all(void)
{
	free_lines();
	if (w.gdev)
		gpio_device_put(w.gdev);
	if (w.chg)
		power_supply_put(w.chg);
	if (w.gauge)
		power_supply_put(w.gauge);
}

static int __init warp_init(void)
{
	struct i2c_client *client;
	unsigned int val;
	int ret;

	init_waitqueue_head(&w.wq);
	timer_setup(&w.guard, guard_fire, 0);

	w.chg = power_supply_get_by_name(CHARGER_NAME);
	w.gauge = power_supply_get_by_name(GAUGE_NAME);
	if (!w.chg || !w.gauge) {
		pr_err("warp: %s or %s missing\n", CHARGER_NAME, GAUGE_NAME);
		ret = -ENODEV;
		goto fail;
	}

	client = i2c_verify_client(w.gauge->dev.parent);
	if (!client) {
		pr_err("warp: the gauge is not an I2C device\n");
		ret = -ENODEV;
		goto fail;
	}
	w.bus = client->adapter;
	w.gauge_client = client;

	/* The charger's regmap is its PMIC's */
	w.pmic = w.chg->dev.parent && w.chg->dev.parent->parent ?
		 dev_get_regmap(w.chg->dev.parent->parent, NULL) : NULL;
	if (!w.pmic || regmap_read(w.pmic, SMB_CHARGING_ENABLE_CMD, &val)) {
		pr_err("warp: PMIC charger registers not reachable\n");
		ret = -ENODEV;
		goto fail;
	}
	/* The mainline driver turns battery charging on at start-up; anything
	 * else means this is not the register it should be */
	if (!(val & SMB_CHARGING_ENABLE_BIT)) {
		pr_err("warp: PMIC charging-enable register reads %#x, not as expected\n", val);
		ret = -ENODEV;
		goto fail;
	}

	w.gdev = gpio_device_find_by_label(TLMM_LABEL);
	if (!w.gdev) {
		pr_err("warp: %s not found\n", TLMM_LABEL);
		ret = -ENODEV;
		goto fail;
	}
	/* The idle state: MCU running, disconnected, clock high */
	w.rst = line(GPIO_MCU_RESET, "warp-mcu-reset", GPIOD_OUT_LOW);
	w.sw1 = line(GPIO_USB_SW1, "warp-usb-switch-1", GPIOD_OUT_LOW);
	w.sw2 = line(GPIO_USB_SW2, "warp-usb-switch-2", GPIOD_OUT_LOW);
	w.clk = line(GPIO_AP_CLK, "warp-ap-clk", GPIOD_OUT_HIGH);
	w.dat = line(GPIO_AP_DATA, "warp-ap-data", GPIOD_IN);
	if (IS_ERR(w.rst) || IS_ERR(w.sw1) || IS_ERR(w.sw2) || IS_ERR(w.clk) || IS_ERR(w.dat)) {
		pr_err("warp: could not take the GPIOs\n");
		ret = -EBUSY;
		goto fail;
	}
	/* OnePlus sets a pull-up on the data line and 16 mA on the outputs.
	 * Mainline's TLMM GPIO chip takes no pin settings (-ENOTSUPP), and
	 * the defaults (pull-down, 2 mA) do: the MCU drives the data line,
	 * and the edges are 20 ms apart. */

	w.nb.notifier_call = psy_changed;
	ret = power_supply_reg_notifier(&w.nb);
	if (ret)
		goto fail;

	w.online = charger_online();
	w.online_since = jiffies;
	read_soc();
	set_state(enable ? "idle" : "off");

	w.thread = kthread_run(warp_thread, NULL, "myeos-warp");
	if (IS_ERR(w.thread)) {
		ret = PTR_ERR(w.thread);
		power_supply_unreg_notifier(&w.nb);
		goto fail;
	}

	pr_info("warp: ready (%s, %s; data line %d)\n", enable ? "on" : "off",
		limit ? "limited" : "full current", gpiod_get_value_cansleep(w.dat));
	return 0;

fail:
	put_all();
	return ret;
}

static void __exit warp_exit(void)
{
	power_supply_unreg_notifier(&w.nb);
	kthread_stop(w.thread);
	timer_delete_sync(&w.guard);
	put_all();
}

module_init(warp_init);
module_exit(warp_exit);

MODULE_DESCRIPTION("Warp Charge 30 for the OnePlus 7 Pro 5G (MyeOS)");
MODULE_LICENSE("GPL");
