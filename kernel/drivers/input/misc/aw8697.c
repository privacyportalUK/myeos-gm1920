// SPDX-License-Identifier: GPL-2.0-only
/*
 * Awinic AW8697 haptic driver
 *
 * Drives the LRA in the chip's closed-loop "continuous" mode, which needs no
 * waveform data, and exposes it as a force-feedback rumble device.
 *
 * Register sequences follow the vendor driver shipped by OnePlus for SM8150.
 */

#include <linux/bitfield.h>
#include <linux/bits.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/i2c.h>
#include <linux/input.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/property.h>
#include <linux/regmap.h>
#include <linux/workqueue.h>

#define AW8697_REG_ID			0x00
#define AW8697_REG_SYSINT		0x02
#define AW8697_REG_SYSINTM		0x03
#define AW8697_REG_SYSCTRL		0x04
#define AW8697_REG_GO			0x05
#define AW8697_REG_DATCTRL		0x2b
#define AW8697_REG_PWMDBG		0x2e
#define AW8697_REG_BSTDBG1		0x31
#define AW8697_REG_BSTDBG2		0x32
#define AW8697_REG_BSTDBG3		0x33
#define AW8697_REG_BSTCFG		0x34
#define AW8697_REG_ANADBG		0x35
#define AW8697_REG_DATDBG		0x39
#define AW8697_REG_BSTDBG4		0x3a
#define AW8697_REG_GLB_STATE		0x46
#define AW8697_REG_BST_AUTO		0x47
#define AW8697_REG_CONT_CTRL		0x48
#define AW8697_REG_F_PRE_H		0x49
#define AW8697_REG_F_PRE_L		0x4a
#define AW8697_REG_TD_H			0x4b
#define AW8697_REG_TD_L			0x4c
#define AW8697_REG_TSET			0x4d
#define AW8697_REG_R_SPARE		0x5d
#define AW8697_REG_ZC_THRSH_H		0x72
#define AW8697_REG_ZC_THRSH_L		0x73
#define AW8697_REG_BEMF_VTHH_H		0x74
#define AW8697_REG_BEMF_VTHH_L		0x75
#define AW8697_REG_BEMF_VTHL_H		0x76
#define AW8697_REG_BEMF_VTHL_L		0x77
#define AW8697_REG_BEMF_NUM		0x78
#define AW8697_REG_TIME_NZC		0x7a
#define AW8697_REG_DRV_LVL		0x7b
#define AW8697_REG_DRV_LVL_OV		0x7c
#define AW8697_REG_MAX			0x7f

#define AW8697_CHIP_ID			0x97

#define AW8697_SYSINTM_UVLO		BIT(5)

#define AW8697_SYSCTRL_PLAY_MODE	GENMASK(3, 2)
#define AW8697_SYSCTRL_PLAY_MODE_CONT	2
#define AW8697_SYSCTRL_BST_MODE		BIT(1)
#define AW8697_SYSCTRL_STANDBY		BIT(0)

#define AW8697_GO_ENABLE		BIT(0)

#define AW8697_DATCTRL_FC		GENMASK(7, 6)
#define AW8697_DATCTRL_FC_1000HZ	3
#define AW8697_DATCTRL_LPF_ENABLE	BIT(5)

#define AW8697_PWMDBG_PWM_MODE		GENMASK(6, 5)
#define AW8697_PWMDBG_PWM_24K		2

#define AW8697_BSTCFG_PEAKCUR		GENMASK(2, 0)
#define AW8697_ANADBG_IOC		GENMASK(3, 2)
#define AW8697_ANADBG_IOC_OCDT		GENMASK(1, 0)
#define AW8697_BSTDBG4_BSTVOL		GENMASK(5, 1)
#define AW8697_BST_AUTO_BST_RAM		BIT(0)

#define AW8697_GLB_STATE_MASK		GENMASK(3, 0)

#define AW8697_CONT_CTRL_ZC_DETEC	BIT(7)
#define AW8697_CONT_CTRL_WAIT_PERIOD	GENMASK(6, 5)
#define AW8697_CONT_CTRL_BY_DRV_TIME	BIT(4)
#define AW8697_CONT_CTRL_CLOSE_PLAYBACK	BIT(3)
#define AW8697_CONT_CTRL_F0_DETECT	BIT(2)
#define AW8697_CONT_CTRL_O2C		BIT(1)
#define AW8697_CONT_CTRL_AUTO_BRK	BIT(0)

#define AW8697_BEMF_NUM_BRK		GENMASK(3, 0)

/* f0 register = 1e9 / (f0 in 0.1 Hz * 260) */
#define AW8697_F0_COEFF			260

/* Defaults for the 170 Hz LRA of the OnePlus 7 series */
#define AW8697_DEFAULT_F0		1700
#define AW8697_DEFAULT_DRV_LVL		85
#define AW8697_DEFAULT_DRV_LVL_OV	105
#define AW8697_CONT_TD			0x009a
#define AW8697_CONT_ZC_THR		0x0ff1
#define AW8697_CONT_NUM_BRK		3

struct aw8697 {
	struct device *dev;
	struct regmap *regmap;
	struct input_dev *input;
	struct gpio_desc *reset;
	struct work_struct work;
	struct mutex lock;	/* serialises access to the chip */
	u32 f0;			/* resonant frequency in units of 0.1 Hz */
	u32 drv_lvl;
	u32 drv_lvl_ov;
	u16 magnitude;
	bool playing;
};

static const struct regmap_config aw8697_regmap_config = {
	.reg_bits = 8,
	.val_bits = 8,
	.max_register = AW8697_REG_MAX,
};

static int aw8697_standby(struct aw8697 *haptic)
{
	int ret;

	ret = regmap_set_bits(haptic->regmap, AW8697_REG_SYSINTM,
			      AW8697_SYSINTM_UVLO);
	if (ret)
		return ret;

	return regmap_set_bits(haptic->regmap, AW8697_REG_SYSCTRL,
			       AW8697_SYSCTRL_STANDBY);
}

static int aw8697_stop(struct aw8697 *haptic)
{
	unsigned int state;
	int ret;

	ret = regmap_clear_bits(haptic->regmap, AW8697_REG_GO, AW8697_GO_ENABLE);
	if (ret)
		return ret;

	/* Wait for the chip to brake the LRA and settle */
	regmap_read_poll_timeout(haptic->regmap, AW8697_REG_GLB_STATE, state,
				 !(state & AW8697_GLB_STATE_MASK), 2000, 120000);

	haptic->playing = false;

	return aw8697_standby(haptic);
}

static int aw8697_play(struct aw8697 *haptic, u16 magnitude)
{
	struct regmap *map = haptic->regmap;
	unsigned int f0_reg, lvl, lvl_ov, status;
	int ret;

	f0_reg = 1000000000 / (haptic->f0 * AW8697_F0_COEFF);
	lvl = max(DIV_ROUND_UP(haptic->drv_lvl * magnitude, 0xffff), 1U);
	lvl_ov = max(DIV_ROUND_UP(haptic->drv_lvl_ov * magnitude, 0xffff), lvl);

	if (haptic->playing) {
		/* Only the strength changes while the LRA is already driven */
		ret = regmap_write(map, AW8697_REG_DRV_LVL, lvl);
		if (ret)
			return ret;
		return regmap_write(map, AW8697_REG_DRV_LVL_OV, lvl_ov);
	}

	/* Continuous mode, boost bypassed, out of standby */
	ret = regmap_update_bits(map, AW8697_REG_SYSCTRL,
				 AW8697_SYSCTRL_PLAY_MODE | AW8697_SYSCTRL_BST_MODE,
				 FIELD_PREP(AW8697_SYSCTRL_PLAY_MODE,
					    AW8697_SYSCTRL_PLAY_MODE_CONT));
	if (ret)
		return ret;
	regmap_clear_bits(map, AW8697_REG_BST_AUTO, AW8697_BST_AUTO_BST_RAM);
	regmap_clear_bits(map, AW8697_REG_SYSCTRL, AW8697_SYSCTRL_STANDBY);
	regmap_read(map, AW8697_REG_SYSINT, &status);	/* clear on read */
	regmap_clear_bits(map, AW8697_REG_SYSINTM, AW8697_SYSINTM_UVLO);

	regmap_write(map, AW8697_REG_F_PRE_H, f0_reg >> 8);
	regmap_write(map, AW8697_REG_F_PRE_L, f0_reg & 0xff);

	regmap_update_bits(map, AW8697_REG_DATCTRL,
			   AW8697_DATCTRL_FC | AW8697_DATCTRL_LPF_ENABLE,
			   FIELD_PREP(AW8697_DATCTRL_FC, AW8697_DATCTRL_FC_1000HZ) |
			   AW8697_DATCTRL_LPF_ENABLE);

	/*
	 * Closed loop with zero-cross detection, started and stopped by the
	 * GO bit, waiting one period, braking automatically at the end.
	 */
	regmap_write(map, AW8697_REG_CONT_CTRL,
		     AW8697_CONT_CTRL_ZC_DETEC | AW8697_CONT_CTRL_CLOSE_PLAYBACK |
		     AW8697_CONT_CTRL_AUTO_BRK);

	regmap_write(map, AW8697_REG_TD_H, AW8697_CONT_TD >> 8);
	regmap_write(map, AW8697_REG_TD_L, AW8697_CONT_TD & 0xff);
	regmap_write(map, AW8697_REG_TSET, 0x12);

	regmap_write(map, AW8697_REG_ZC_THRSH_H, AW8697_CONT_ZC_THR >> 8);
	regmap_write(map, AW8697_REG_ZC_THRSH_L, AW8697_CONT_ZC_THR & 0xff);

	regmap_write(map, AW8697_REG_BEMF_VTHH_H, 0x10);
	regmap_write(map, AW8697_REG_BEMF_VTHH_L, 0x08);
	regmap_write(map, AW8697_REG_BEMF_VTHL_H, 0x03);
	regmap_write(map, AW8697_REG_BEMF_VTHL_L, 0xf8);
	regmap_update_bits(map, AW8697_REG_BEMF_NUM, AW8697_BEMF_NUM_BRK,
			   AW8697_CONT_NUM_BRK);
	regmap_write(map, AW8697_REG_TIME_NZC, 0x23);

	regmap_write(map, AW8697_REG_DRV_LVL, lvl);
	regmap_write(map, AW8697_REG_DRV_LVL_OV, lvl_ov);

	ret = regmap_set_bits(map, AW8697_REG_GO, AW8697_GO_ENABLE);
	if (ret)
		return ret;

	haptic->playing = true;

	return 0;
}

static void aw8697_work(struct work_struct *work)
{
	struct aw8697 *haptic = container_of(work, struct aw8697, work);
	u16 magnitude = READ_ONCE(haptic->magnitude);
	int ret;

	mutex_lock(&haptic->lock);

	if (magnitude)
		ret = aw8697_play(haptic, magnitude);
	else if (haptic->playing)
		ret = aw8697_stop(haptic);
	else
		ret = 0;

	mutex_unlock(&haptic->lock);

	if (ret)
		dev_err(haptic->dev, "failed to %s: %d\n",
			magnitude ? "start" : "stop", ret);
}

static int aw8697_play_effect(struct input_dev *dev, void *data,
			      struct ff_effect *effect)
{
	struct aw8697 *haptic = input_get_drvdata(dev);

	WRITE_ONCE(haptic->magnitude, max(effect->u.rumble.strong_magnitude,
					  effect->u.rumble.weak_magnitude));
	schedule_work(&haptic->work);

	return 0;
}

static void aw8697_close(struct input_dev *dev)
{
	struct aw8697 *haptic = input_get_drvdata(dev);

	cancel_work_sync(&haptic->work);

	mutex_lock(&haptic->lock);
	if (haptic->playing)
		aw8697_stop(haptic);
	mutex_unlock(&haptic->lock);
}

static int aw8697_hw_init(struct aw8697 *haptic)
{
	struct regmap *map = haptic->regmap;
	unsigned int id;
	int ret;

	gpiod_set_value_cansleep(haptic->reset, 1);
	usleep_range(2000, 3000);
	gpiod_set_value_cansleep(haptic->reset, 0);
	usleep_range(5000, 6000);

	ret = regmap_read(map, AW8697_REG_ID, &id);
	if (ret)
		return dev_err_probe(haptic->dev, ret, "failed to read chip ID\n");
	if (id != AW8697_CHIP_ID)
		return dev_err_probe(haptic->dev, -ENODEV,
				     "unexpected chip ID 0x%02x\n", id);

	ret = aw8697_standby(haptic);
	if (ret)
		return ret;

	regmap_update_bits(map, AW8697_REG_PWMDBG, AW8697_PWMDBG_PWM_MODE,
			   FIELD_PREP(AW8697_PWMDBG_PWM_MODE, AW8697_PWMDBG_PWM_24K));

	/* Boost converter and protection settings from the vendor driver */
	regmap_write(map, AW8697_REG_BSTDBG1, 0x30);
	regmap_write(map, AW8697_REG_BSTDBG2, 0xeb);
	regmap_write(map, AW8697_REG_BSTDBG3, 0xd4);
	regmap_write(map, AW8697_REG_TSET, 0x12);
	regmap_write(map, AW8697_REG_R_SPARE, 0x68);
	regmap_update_bits(map, AW8697_REG_ANADBG,
			   AW8697_ANADBG_IOC | AW8697_ANADBG_IOC_OCDT,
			   AW8697_ANADBG_IOC | AW8697_ANADBG_IOC_OCDT);
	regmap_update_bits(map, AW8697_REG_BSTCFG, AW8697_BSTCFG_PEAKCUR,
			   FIELD_PREP(AW8697_BSTCFG_PEAKCUR, 7));
	regmap_update_bits(map, AW8697_REG_BSTDBG4, AW8697_BSTDBG4_BSTVOL,
			   FIELD_PREP(AW8697_BSTDBG4_BSTVOL, 0x11));

	return regmap_write(map, AW8697_REG_DATDBG, 0x80);
}

static int aw8697_probe(struct i2c_client *client)
{
	struct device *dev = &client->dev;
	struct aw8697 *haptic;
	int ret;

	haptic = devm_kzalloc(dev, sizeof(*haptic), GFP_KERNEL);
	if (!haptic)
		return -ENOMEM;

	haptic->dev = dev;
	mutex_init(&haptic->lock);
	INIT_WORK(&haptic->work, aw8697_work);

	haptic->f0 = AW8697_DEFAULT_F0;
	haptic->drv_lvl = AW8697_DEFAULT_DRV_LVL;
	haptic->drv_lvl_ov = AW8697_DEFAULT_DRV_LVL_OV;
	device_property_read_u32(dev, "awinic,f0-preset", &haptic->f0);
	device_property_read_u32(dev, "awinic,drive-level", &haptic->drv_lvl);
	device_property_read_u32(dev, "awinic,overdrive-level", &haptic->drv_lvl_ov);
	if (haptic->f0 < 500 || haptic->f0 > 5000 ||
	    haptic->drv_lvl > 0xff || haptic->drv_lvl_ov > 0xff)
		return dev_err_probe(dev, -EINVAL, "invalid LRA parameters\n");

	haptic->regmap = devm_regmap_init_i2c(client, &aw8697_regmap_config);
	if (IS_ERR(haptic->regmap))
		return dev_err_probe(dev, PTR_ERR(haptic->regmap),
				     "failed to init regmap\n");

	haptic->reset = devm_gpiod_get(dev, "reset", GPIOD_OUT_HIGH);
	if (IS_ERR(haptic->reset))
		return dev_err_probe(dev, PTR_ERR(haptic->reset),
				     "failed to get reset GPIO\n");

	ret = aw8697_hw_init(haptic);
	if (ret)
		return ret;

	haptic->input = devm_input_allocate_device(dev);
	if (!haptic->input)
		return -ENOMEM;

	haptic->input->name = "aw8697-haptics";
	haptic->input->id.bustype = BUS_I2C;
	haptic->input->close = aw8697_close;
	input_set_drvdata(haptic->input, haptic);
	input_set_capability(haptic->input, EV_FF, FF_RUMBLE);

	ret = input_ff_create_memless(haptic->input, NULL, aw8697_play_effect);
	if (ret)
		return dev_err_probe(dev, ret, "failed to create FF device\n");

	return input_register_device(haptic->input);
}

static const struct of_device_id aw8697_of_match[] = {
	{ .compatible = "awinic,aw8697" },
	{ }
};
MODULE_DEVICE_TABLE(of, aw8697_of_match);

static struct i2c_driver aw8697_driver = {
	.driver = {
		.name = "aw8697-haptics",
		.of_match_table = aw8697_of_match,
	},
	.probe = aw8697_probe,
};
module_i2c_driver(aw8697_driver);

MODULE_DESCRIPTION("Awinic AW8697 haptic driver");
MODULE_LICENSE("GPL");
