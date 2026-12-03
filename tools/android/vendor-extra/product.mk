# MyeOS Android: what MyeOS adds to LineageOS for the OnePlus 7 Pro 5G (guacamoleg).
# build.sh copies this directory to vendor/extra, which LineageOS inherits (vendor/lineage/config/common.mk);
# the board side (the vendor SELinux policy) is BoardConfigExtra.mk, included by the device tree (a MyeOS patch).
# See docs/MYEOS-ANDROID.md.

PRODUCT_PACKAGES += \
    MyeOS \
    MyeosFrameworksOverlay \
    MyeosSystemUIOverlay \
    myeos-slot \
    myeos-slot.conf \
    myeos-slot.rc \
    myeos-ssr.rc
