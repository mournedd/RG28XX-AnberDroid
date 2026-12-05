// SPDX-License-Identifier: GPL-2.0
/*
 * Anbernic RG28XX 480x640 RGB panel support for the Allwinner 4.9 BSP.
 *
 * The panel is configured over a write-only, GPIO-driven 9-bit serial bus.
 * GPIO indices and the command stream are documented by BaseOS's public H700
 * firmware analysis.  This is an independent driver for the public H700 BSP.
 */

#include "rg28xx_panel.h"

#define RG28XX_SPI_CLK 0
#define RG28XX_SPI_DATA 1
#define RG28XX_SPI_CS 2
#define RG28XX_RESET 3
#define RG28XX_POWER 4
#define RG28XX_DATA 0x100
#define RG28XX_DELAY 0x8000

static const u16 rg28xx_init_sequence[] = {
	0x0ff, 0x177, 0x101, 0x100, 0x100, 0x113, 0x0ef, 0x108,
	0x0ff, 0x177, 0x101, 0x100, 0x100, 0x110, 0x0c0, 0x14f,
	0x100, 0x0c1, 0x110, 0x102, 0x0c2, 0x107, 0x102, 0x0c3,
	0x102, 0x110, 0x102, 0x0c7, 0x104, 0x0cc, 0x110, 0x0b0,
	0x100, 0x110, 0x117, 0x10d, 0x111, 0x106, 0x105, 0x108,
	0x107, 0x11f, 0x104, 0x111, 0x10e, 0x129, 0x130, 0x11f,
	0x0b1, 0x100, 0x10d, 0x114, 0x10e, 0x111, 0x106, 0x104,
	0x108, 0x108, 0x120, 0x105, 0x113, 0x113, 0x126, 0x130,
	0x11f, 0x0ff, 0x177, 0x101, 0x100, 0x100, 0x111, 0x0b0,
	0x165, 0x0b1, 0x171, 0x0b2, 0x187, 0x0b3, 0x180, 0x0b5,
	0x14d, 0x0b7, 0x185, 0x0b8, 0x120, 0x0c1, 0x178, 0x0c2,
	0x178, 0x0d0, 0x188, 0x0ee, 0x142, 0x0e0, 0x100, 0x100,
	0x102, 0x0e1, 0x104, 0x1a0, 0x106, 0x1a0, 0x105, 0x1a0,
	0x107, 0x1a0, 0x100, 0x144, 0x144, 0x0e2, 0x100, 0x100,
	0x100, 0x100, 0x100, 0x100, 0x100, 0x100, 0x100, 0x100,
	0x100, 0x100,
	0x0e3, 0x100, 0x100, 0x122, 0x122, 0x0e4, 0x144, 0x144,
	0x0e5, 0x10c, 0x190, 0x1a0, 0x1a0, 0x10e, 0x192, 0x1a0,
	0x1a0, 0x108, 0x18c, 0x1a0, 0x1a0, 0x10a, 0x18e, 0x1a0,
	0x1a0, 0x0e6, 0x100, 0x100, 0x122, 0x122, 0x0e7, 0x144,
	0x144, 0x0e8, 0x10d, 0x191, 0x1a0, 0x1a0, 0x10f, 0x193,
	0x1a0, 0x1a0, 0x109, 0x18d, 0x1a0, 0x1a0, 0x10b, 0x18f,
	0x1a0, 0x1a0, 0x0eb, 0x100, 0x100, 0x1e4, 0x1e4, 0x144,
	0x100, 0x140, 0x0ed, 0x1ff, 0x1f5, 0x147, 0x16f, 0x10b,
	0x1a1, 0x1ba, 0x1ff, 0x1ff, 0x1ab, 0x11a, 0x1b0, 0x1f6,
	0x174, 0x15f, 0x1ff, 0x0ef, 0x108, 0x108, 0x108, 0x145,
	0x13f, 0x154, 0x0ff, 0x177, 0x101, 0x100, 0x100, 0x100,
	0x0ff, 0x177, 0x101, 0x100, 0x100, 0x113, 0x0e6, 0x116,
	0x0e8, 0x100, 0x10e, 0x0ff, 0x177, 0x101, 0x100, 0x100,
	0x100, 0x036, 0x110, 0x011, RG28XX_DELAY | 120,
	0x0ff, 0x177, 0x101, 0x100, 0x100, 0x113, 0x0e8, 0x100,
	0x10c, RG28XX_DELAY | 10, 0x0e8, 0x100, 0x100,
	0x0ff, 0x177, 0x101, 0x100, 0x100, 0x100, 0x029, 0x035, 0x100,
};

static void rg28xx_spi_write(u32 sel, u16 value)
{
	int bit;

	sunxi_lcd_gpio_set_value(sel, RG28XX_SPI_CS, 0);
	for (bit = 8; bit >= 0; bit--) {
		sunxi_lcd_gpio_set_value(sel, RG28XX_SPI_CLK, 0);
		sunxi_lcd_gpio_set_value(sel, RG28XX_SPI_DATA,
					 (value >> bit) & 1);
		sunxi_lcd_delay_us(1);
		sunxi_lcd_gpio_set_value(sel, RG28XX_SPI_CLK, 1);
		sunxi_lcd_delay_us(1);
	}
	sunxi_lcd_gpio_set_value(sel, RG28XX_SPI_CS, 1);
}

static void rg28xx_command(u32 sel, u8 command)
{
	rg28xx_spi_write(sel, command);
}

static void lcd_panel_fog_fj035fhd05_v1_init(u32 sel)
{
	u32 i;

	sunxi_lcd_gpio_set_value(sel, RG28XX_RESET, 1);
	sunxi_lcd_delay_ms(15);
	sunxi_lcd_gpio_set_value(sel, RG28XX_RESET, 0);
	sunxi_lcd_delay_ms(50);
	sunxi_lcd_gpio_set_value(sel, RG28XX_RESET, 1);
	sunxi_lcd_delay_ms(100);

	for (i = 0; i < ARRAY_SIZE(rg28xx_init_sequence); i++) {
		u16 value = rg28xx_init_sequence[i];

		if (value & RG28XX_DELAY)
			sunxi_lcd_delay_ms(value & ~RG28XX_DELAY);
		else
			rg28xx_spi_write(sel, value);
	}
}

static void rg28xx_cfg_panel_info(struct panel_extend_para *info)
{
	u32 i;
	static const u32 cmap[2][3][4] = {
		{
			{ LCD_CMAP_G0, LCD_CMAP_B1, LCD_CMAP_G2, LCD_CMAP_B3 },
			{ LCD_CMAP_B0, LCD_CMAP_R1, LCD_CMAP_B2, LCD_CMAP_R3 },
			{ LCD_CMAP_R0, LCD_CMAP_G1, LCD_CMAP_R2, LCD_CMAP_G3 },
		}, {
			{ LCD_CMAP_B3, LCD_CMAP_G2, LCD_CMAP_B1, LCD_CMAP_G0 },
			{ LCD_CMAP_R3, LCD_CMAP_B2, LCD_CMAP_R1, LCD_CMAP_B0 },
			{ LCD_CMAP_G3, LCD_CMAP_R2, LCD_CMAP_G1, LCD_CMAP_R0 },
		},
	};

	for (i = 0; i < 256; i++)
		info->lcd_gamma_tbl[i] = (i << 16) | (i << 8) | i;
	memcpy(info->lcd_cmap_tbl, cmap, sizeof(cmap));
}

static void rg28xx_power_on(u32 sel)
{
	sunxi_lcd_power_enable(sel, 0);
	sunxi_lcd_gpio_set_value(sel, RG28XX_POWER, 1);
	sunxi_lcd_pin_cfg(sel, 1);
}

static void rg28xx_power_off(u32 sel)
{
	sunxi_lcd_pin_cfg(sel, 0);
	sunxi_lcd_gpio_set_value(sel, RG28XX_POWER, 0);
	sunxi_lcd_power_disable(sel, 0);
}

static void rg28xx_backlight_on(u32 sel)
{
	sunxi_lcd_pwm_enable(sel);
	sunxi_lcd_backlight_enable(sel);
}

static void rg28xx_backlight_off(u32 sel)
{
	sunxi_lcd_backlight_disable(sel);
	sunxi_lcd_pwm_disable(sel);
}

static void rg28xx_panel_exit(u32 sel)
{
	rg28xx_command(sel, 0x28);
	sunxi_lcd_delay_ms(10);
	rg28xx_command(sel, 0x10);
	sunxi_lcd_delay_ms(120);
}

static s32 rg28xx_open_flow(u32 sel)
{
	LCD_OPEN_FUNC(sel, rg28xx_power_on, 30);
	LCD_OPEN_FUNC(sel, lcd_panel_fog_fj035fhd05_v1_init, 50);
	LCD_OPEN_FUNC(sel, sunxi_lcd_tcon_enable, 100);
	LCD_OPEN_FUNC(sel, rg28xx_backlight_on, 0);
	return 0;
}

static s32 rg28xx_close_flow(u32 sel)
{
	LCD_CLOSE_FUNC(sel, rg28xx_backlight_off, 0);
	LCD_CLOSE_FUNC(sel, sunxi_lcd_tcon_disable, 0);
	LCD_CLOSE_FUNC(sel, rg28xx_panel_exit, 0);
	LCD_CLOSE_FUNC(sel, rg28xx_power_off, 500);
	return 0;
}

static s32 rg28xx_user_defined(u32 sel, u32 para1, u32 para2, u32 para3)
{
	return 0;
}

struct __lcd_panel rg28xx_panel = {
	.name = "fog_fj035fhd05_v1",
	.func = {
		.cfg_panel_info = rg28xx_cfg_panel_info,
		.cfg_open_flow = rg28xx_open_flow,
		.cfg_close_flow = rg28xx_close_flow,
		.lcd_user_defined_func = rg28xx_user_defined,
	},
};
