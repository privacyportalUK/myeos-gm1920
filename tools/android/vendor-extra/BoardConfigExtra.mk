# MyeOS Android: board settings, included by device/oneplus/guacamoleg/BoardConfig.mk (a MyeOS patch)

# myeos-slot's vendor service and its answer (vendor), the request the switch tile sets (system_ext)
BOARD_VENDOR_SEPOLICY_DIRS += vendor/extra/sepolicy/vendor
SYSTEM_EXT_PUBLIC_SEPOLICY_DIRS += vendor/extra/sepolicy/public
SYSTEM_EXT_PRIVATE_SEPOLICY_DIRS += vendor/extra/sepolicy/private

# MyeOS's animation in place of LineageOS's (vendor/lineage/bootanimation takes it as it is; it is made by
# branding/make-android-animation.sh, with the shutdown one in media/)
TARGET_BOOTANIMATION := vendor/extra/media/bootanimation.zip
