// SPDX-License-Identifier: GPL-2.0
/*
 * myeos_ir: power for the infrared light of the proximity sensor behind the
 * display (STK2232) while the module is loaded.
 *
 * Android's kernel has a small driver for this ("oneplus-infrared"): the
 * light's supply is the PM8150L's LDO9, set to 2.96 V with a 20 mA load, and
 * the sensor library switches it on while it uses the sensor. The mainline
 * device tree leaves the regulator off, so the sensor reads "far" whatever
 * is in front of it.
 *
 * A test module: load it to give the light power, unload it to take it away.
 */
#include <linux/err.h>
#include <linux/module.h>
#include <linux/regulator/consumer.h>

#define IR_UV		2960000
#define IR_LOAD_UA	20000

static struct regulator *vdd;

static int __init myeos_ir_init(void)
{
	int ret;

	vdd = regulator_get(NULL, "ldo9");
	if (IS_ERR(vdd))
		return PTR_ERR(vdd);

	/* the PM8150L's LDO9 and no other: its range is 2.704 to 2.96 V */
	ret = regulator_get_voltage(vdd);
	if (ret < 2600000 || ret > 3000000) {
		pr_err("myeos_ir: ldo9 is at %d uV, not the infrared light's supply\n", ret);
		regulator_put(vdd);
		return -ENODEV;
	}

	ret = regulator_set_voltage(vdd, IR_UV, IR_UV);
	if (ret)
		pr_warn("myeos_ir: could not set %d uV: %d\n", IR_UV, ret);
	ret = regulator_set_load(vdd, IR_LOAD_UA);
	if (ret)
		pr_warn("myeos_ir: could not set the load: %d\n", ret);

	ret = regulator_enable(vdd);
	if (ret) {
		regulator_put(vdd);
		return ret;
	}

	pr_info("myeos_ir: the proximity sensor's infrared light has power (%d uV)\n",
		regulator_get_voltage(vdd));
	return 0;
}

static void __exit myeos_ir_exit(void)
{
	regulator_disable(vdd);
	regulator_set_load(vdd, 0);
	regulator_put(vdd);
	pr_info("myeos_ir: the infrared light's power is off\n");
}

module_init(myeos_ir_init);
module_exit(myeos_ir_exit);

MODULE_DESCRIPTION("Power for the OnePlus 7 Pro's infrared proximity light");
MODULE_LICENSE("GPL");
