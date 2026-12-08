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
    myeos-carrier \
    myeos-carrier.conf \
    myeos-carrier.rc \
    myeos-ssr.rc \
    myeos-shutdown.rc \
    shutdownanimation.zip

# init keeps SurfaceFlinger and the animation going while the system goes down, and plays
# /product/media/shutdownanimation.zip (MyeOS's animation, as MyeOS Linux shows when it stops)
PRODUCT_PRODUCT_PROPERTIES += \
    ro.init.shutdown_animation=true
