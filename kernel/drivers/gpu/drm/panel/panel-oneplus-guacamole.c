// SPDX-License-Identifier: GPL-2.0-only
/*
 * DRM driver for the Samsung DSC command-mode AMOLED panel used in the
 * OnePlus 7 Pro and OnePlus 7 Pro 5G (1440x3120, 4 lanes, DSC 1.1, 8 bpp).
 *
 * The init sequence was generated with linux-mdss-dsi-panel-driver-generator
 * from the vendor device tree ("samsung dsc cmd mode oneplus dsi panel").
 * Power sequencing follows the vendor dsi_panel.c: vddio (1.8 V), 20 ms,
 * VCI enable (POC GPIO), then reset after the DSI lanes are in LP-11.
 *
 * Copyright (c) 2013, The Linux Foundation. All rights reserved.
 */

#include <linux/backlight.h>
#include <linux/delay.h>
#include <linux/gpio/consumer.h>
#include <linux/mod_devicetable.h>
#include <linux/module.h>
#include <linux/regulator/consumer.h>

#include <video/mipi_display.h>

#include <drm/display/drm_dsc.h>
#include <drm/display/drm_dsc_helper.h>
#include <drm/drm_mipi_dsi.h>
#include <drm/drm_modes.h>
#include <drm/drm_panel.h>
#include <drm/drm_probe_helper.h>

#define GUACAMOLE_HDISPLAY	1440
#define GUACAMOLE_VDISPLAY	3120
#define GUACAMOLE_BL_MAX	2047

/*
 * The panel refreshes itself at 60 or 90 Hz. The vendor command sets for the
 * two rates differ in one value only: bit 4 of WRITE_CONTROL_DISPLAY.
 */
#define GUACAMOLE_CTRL_BCTRL	0x20
#define GUACAMOLE_CTRL_90HZ	0x10

static unsigned int refresh = 90;
module_param(refresh, uint, 0444);
MODULE_PARM_DESC(refresh, "Panel refresh rate in Hz, 60 or 90 (default 90)");

struct guacamole_panel {
	struct drm_panel panel;
	struct mipi_dsi_device *dsi;
	struct drm_dsc_config dsc;
	struct regulator *vddio;
	struct regulator *vci;
	struct gpio_desc *reset_gpio;
};

static inline struct guacamole_panel *to_guacamole_panel(struct drm_panel *panel)
{
	return container_of(panel, struct guacamole_panel, panel);
}

static void guacamole_panel_reset(struct guacamole_panel *ctx)
{
	/* qcom,mdss-dsi-reset-sequence = <1 8>, <0 1>, <1 5> (ms) */
	gpiod_set_value_cansleep(ctx->reset_gpio, 0);
	usleep_range(8000, 9000);
	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	usleep_range(1000, 2000);
	gpiod_set_value_cansleep(ctx->reset_gpio, 0);
	usleep_range(5000, 6000);
}

static int guacamole_panel_on(struct guacamole_panel *ctx)
{
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	ctx->dsi->mode_flags |= MIPI_DSI_MODE_LPM;

	mipi_dsi_compression_mode_multi(&dsi_ctx, true);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc3, 0x00);
	/* Vendor PPS write: DSC 8 bpc / 8 bpp, slice 720x65, chunk 720 */
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0x0a,
				     0x10, 0x00, 0x00, 0x89, 0x30, 0x80, 0x0c,
				     0x30, 0x05, 0xa0, 0x00, 0x41, 0x02, 0xd0,
				     0x02, 0xd0, 0x02, 0x00, 0x02, 0xc2, 0x00,
				     0x20, 0x06, 0x58, 0x00, 0x0a, 0x00, 0x0f,
				     0x01, 0xe0, 0x01, 0x2d, 0x18, 0x00, 0x10,
				     0xf0, 0x03, 0x0c, 0x20, 0x00, 0x06, 0x0b,
				     0x0b, 0x33, 0x0e, 0x1c, 0x2a, 0x38, 0x46,
				     0x54, 0x62, 0x69, 0x70, 0x77, 0x79, 0x7b,
				     0x7d, 0x7e, 0x01, 0x02, 0x01, 0x00, 0x09,
				     0x40, 0x09, 0xbe, 0x19, 0xfc, 0x19, 0xfa,
				     0x19, 0xf8, 0x1a, 0x38, 0x1a, 0x78, 0x1a,
				     0xb6, 0x2a, 0xb6, 0x2a, 0xf4, 0x2a, 0xf4,
				     0x4b, 0x34, 0x63, 0x74, 0x00);
	mipi_dsi_dcs_exit_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_usleep_range(&dsi_ctx, 10000, 11000);
	mipi_dsi_dcs_set_tear_on_multi(&dsi_ctx, MIPI_DSI_DCS_TEAR_MODE_VBLANK);
	mipi_dsi_dcs_set_column_address_multi(&dsi_ctx, 0, GUACAMOLE_HDISPLAY - 1);
	mipi_dsi_dcs_set_page_address_multi(&dsi_ctx, 0, GUACAMOLE_VDISPLAY - 1);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb9,
				     0x01, 0xc0, 0x3c, 0x0b, 0x00, 0x00, 0x00,
				     0x11, 0x03);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x45);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb5, 0x48);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x1e);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc5,
				     0x09, 0x10, 0xb4, 0x24, 0xfb);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x37);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xc5,
				     0x04, 0xff, 0x00, 0x01, 0x64);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x86);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xeb, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xfc, 0xa5, 0xa5);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0x5a, 0x5a);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x05);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb1, 0x01);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb0, 0x02);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xb5, 0xd3);
	/* WRITE_CONTROL_DISPLAY: brightness control block on */
	if (refresh == 60)
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, MIPI_DCS_WRITE_CONTROL_DISPLAY,
					     GUACAMOLE_CTRL_BCTRL);
	else
		mipi_dsi_dcs_write_seq_multi(&dsi_ctx, MIPI_DCS_WRITE_CONTROL_DISPLAY,
					     GUACAMOLE_CTRL_BCTRL | GUACAMOLE_CTRL_90HZ);
	mipi_dsi_dcs_write_seq_multi(&dsi_ctx, 0xf0, 0xa5, 0xa5);
	mipi_dsi_dcs_set_display_on_multi(&dsi_ctx);

	return dsi_ctx.accum_err;
}

static int guacamole_panel_off(struct guacamole_panel *ctx)
{
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };

	ctx->dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;

	mipi_dsi_dcs_set_display_off_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 10);
	mipi_dsi_dcs_enter_sleep_mode_multi(&dsi_ctx);
	mipi_dsi_msleep(&dsi_ctx, 120);

	return dsi_ctx.accum_err;
}

static int guacamole_panel_prepare(struct drm_panel *panel)
{
	struct guacamole_panel *ctx = to_guacamole_panel(panel);
	struct mipi_dsi_multi_context dsi_ctx = { .dsi = ctx->dsi };
	struct device *dev = &ctx->dsi->dev;
	struct drm_dsc_picture_parameter_set pps;
	int ret;

	ret = regulator_enable(ctx->vddio);
	if (ret) {
		dev_err(dev, "Failed to enable vddio: %d\n", ret);
		return ret;
	}
	/* qcom,supply-post-on-sleep = <20> */
	msleep(20);

	ret = regulator_enable(ctx->vci);
	if (ret) {
		dev_err(dev, "Failed to enable vci: %d\n", ret);
		goto err_vddio;
	}

	guacamole_panel_reset(ctx);

	ret = guacamole_panel_on(ctx);
	if (ret < 0) {
		dev_err(dev, "Failed to initialize panel: %d\n", ret);
		goto err_reset;
	}

	drm_dsc_pps_payload_pack(&pps, &ctx->dsc);
	mipi_dsi_picture_parameter_set_multi(&dsi_ctx, &pps);
	mipi_dsi_compression_mode_multi(&dsi_ctx, true);
	if (dsi_ctx.accum_err) {
		ret = dsi_ctx.accum_err;
		dev_err(dev, "Failed to set up DSC: %d\n", ret);
		goto err_reset;
	}

	msleep(28);

	return 0;

err_reset:
	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	regulator_disable(ctx->vci);
err_vddio:
	regulator_disable(ctx->vddio);
	return ret;
}

static int guacamole_panel_unprepare(struct drm_panel *panel)
{
	struct guacamole_panel *ctx = to_guacamole_panel(panel);
	struct device *dev = &ctx->dsi->dev;
	int ret;

	ret = guacamole_panel_off(ctx);
	if (ret < 0)
		dev_err(dev, "Failed to un-initialize panel: %d\n", ret);

	gpiod_set_value_cansleep(ctx->reset_gpio, 1);
	regulator_disable(ctx->vci);
	regulator_disable(ctx->vddio);

	return 0;
}

/*
 * Command mode: the porches below only describe the transfer window used by
 * the vendor driver (qcom,mdss-mdp-transfer-time-us); the panel self-refreshes.
 * Both modes need the same link rate, so the pixel clock is the same.
 */
static const struct drm_display_mode guacamole_panel_mode_60 = {
	.clock = (1440 + 16 + 8 + 8) * (3120 + 400 + 28 + 1156) * 60 / 1000,
	.hdisplay = 1440,
	.hsync_start = 1440 + 16,
	.hsync_end = 1440 + 16 + 8,
	.htotal = 1440 + 16 + 8 + 8,
	.vdisplay = 3120,
	.vsync_start = 3120 + 400,
	.vsync_end = 3120 + 400 + 28,
	.vtotal = 3120 + 400 + 28 + 1156,
	.width_mm = 71,
	.height_mm = 154,
	.type = DRM_MODE_TYPE_DRIVER | DRM_MODE_TYPE_PREFERRED,
};

static const struct drm_display_mode guacamole_panel_mode_90 = {
	.clock = (1440 + 16 + 8 + 8) * (3120 + 4 + 4 + 8) * 90 / 1000,
	.hdisplay = 1440,
	.hsync_start = 1440 + 16,
	.hsync_end = 1440 + 16 + 8,
	.htotal = 1440 + 16 + 8 + 8,
	.vdisplay = 3120,
	.vsync_start = 3120 + 4,
	.vsync_end = 3120 + 4 + 4,
	.vtotal = 3120 + 4 + 4 + 8,
	.width_mm = 71,
	.height_mm = 154,
	.type = DRM_MODE_TYPE_DRIVER | DRM_MODE_TYPE_PREFERRED,
};

static int guacamole_panel_get_modes(struct drm_panel *panel,
				     struct drm_connector *connector)
{
	return drm_connector_helper_get_modes_fixed(connector,
			refresh == 60 ? &guacamole_panel_mode_60 :
					&guacamole_panel_mode_90);
}

static const struct drm_panel_funcs guacamole_panel_funcs = {
	.prepare = guacamole_panel_prepare,
	.unprepare = guacamole_panel_unprepare,
	.get_modes = guacamole_panel_get_modes,
};

static int guacamole_panel_bl_update_status(struct backlight_device *bl)
{
	struct mipi_dsi_device *dsi = bl_get_data(bl);
	u16 brightness = backlight_get_brightness(bl);
	int ret;

	dsi->mode_flags &= ~MIPI_DSI_MODE_LPM;
	/* 11-bit brightness, big endian (qcom,mdss-bl-high2bit) */
	ret = mipi_dsi_dcs_set_display_brightness_large(dsi, brightness);
	dsi->mode_flags |= MIPI_DSI_MODE_LPM;

	return ret < 0 ? ret : 0;
}

static const struct backlight_ops guacamole_panel_bl_ops = {
	.update_status = guacamole_panel_bl_update_status,
};

static struct backlight_device *
guacamole_panel_create_backlight(struct mipi_dsi_device *dsi)
{
	struct device *dev = &dsi->dev;
	const struct backlight_properties props = {
		.type = BACKLIGHT_RAW,
		/* qcom,mdss-brightness-default-val = <200> */
		.brightness = 200,
		.max_brightness = GUACAMOLE_BL_MAX,
	};

	return devm_backlight_device_register(dev, dev_name(dev), dev, dsi,
					      &guacamole_panel_bl_ops, &props);
}

static int guacamole_panel_probe(struct mipi_dsi_device *dsi)
{
	struct device *dev = &dsi->dev;
	struct guacamole_panel *ctx;
	int ret;

	ctx = devm_drm_panel_alloc(dev, struct guacamole_panel, panel,
				   &guacamole_panel_funcs,
				   DRM_MODE_CONNECTOR_DSI);
	if (IS_ERR(ctx))
		return PTR_ERR(ctx);

	ctx->vddio = devm_regulator_get(dev, "vddio");
	if (IS_ERR(ctx->vddio))
		return dev_err_probe(dev, PTR_ERR(ctx->vddio),
				     "Failed to get vddio regulator\n");

	ctx->vci = devm_regulator_get(dev, "vci");
	if (IS_ERR(ctx->vci))
		return dev_err_probe(dev, PTR_ERR(ctx->vci),
				     "Failed to get vci regulator\n");

	/* The bootloader leaves the panel on; keep it in reset until prepare */
	ctx->reset_gpio = devm_gpiod_get(dev, "reset", GPIOD_OUT_HIGH);
	if (IS_ERR(ctx->reset_gpio))
		return dev_err_probe(dev, PTR_ERR(ctx->reset_gpio),
				     "Failed to get reset-gpios\n");

	ctx->dsi = dsi;
	mipi_dsi_set_drvdata(dsi, ctx);

	dsi->lanes = 4;
	dsi->format = MIPI_DSI_FMT_RGB888;
	dsi->mode_flags = MIPI_DSI_MODE_NO_EOT_PACKET |
			  MIPI_DSI_CLOCK_NON_CONTINUOUS | MIPI_DSI_MODE_LPM;

	/* qcom,mdss-dsi-lp11-init: reset only once lanes are in LP-11 */
	ctx->panel.prepare_prev_first = true;

	ctx->panel.backlight = guacamole_panel_create_backlight(dsi);
	if (IS_ERR(ctx->panel.backlight))
		return dev_err_probe(dev, PTR_ERR(ctx->panel.backlight),
				     "Failed to create backlight\n");

	ret = devm_drm_panel_add(dev, &ctx->panel);
	if (ret)
		return ret;

	/* This panel only supports DSC; unconditionally enable it */
	dsi->dsc = &ctx->dsc;

	ctx->dsc.dsc_version_major = 1;
	ctx->dsc.dsc_version_minor = 1;
	ctx->dsc.slice_height = 65;
	ctx->dsc.slice_width = 720;
	ctx->dsc.slice_count = GUACAMOLE_HDISPLAY / ctx->dsc.slice_width;
	ctx->dsc.bits_per_component = 8;
	ctx->dsc.bits_per_pixel = 8 << 4; /* 4 fractional bits */
	ctx->dsc.block_pred_enable = true;

	return devm_mipi_dsi_attach(dev, dsi);
}

static const struct of_device_id guacamole_panel_of_match[] = {
	{ .compatible = "oneplus,guacamole-panel" },
	{ /* sentinel */ }
};
MODULE_DEVICE_TABLE(of, guacamole_panel_of_match);

static struct mipi_dsi_driver guacamole_panel_driver = {
	.probe = guacamole_panel_probe,
	.driver = {
		.name = "panel-oneplus-guacamole",
		.of_match_table = guacamole_panel_of_match,
	},
};
module_mipi_dsi_driver(guacamole_panel_driver);

MODULE_DESCRIPTION("DRM driver for the OnePlus 7 Pro Samsung DSC AMOLED panel");
MODULE_LICENSE("GPL");
