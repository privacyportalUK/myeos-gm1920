/* Make macOS attach a USB device afresh, as if its cable had been pulled
 * and put back.
 *
 *   cc -o usb-replug usb-replug.c -framework IOKit -framework CoreFoundation
 *   usb-replug 1d6b 0104          (the phone's USB network link)
 *
 * For when the phone is on USB and macOS has left it without a network
 * interface, which is what a Mac does with a link whose address it has not
 * seen before if its screen is locked at that moment. It stays that way
 * after the Mac is unlocked, until the device is attached again. Needs no
 * special rights. It does not help while the Mac is still locked.
 */
#include <stdio.h>
#include <stdlib.h>
#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <IOKit/IOCFPlugIn.h>
#include <IOKit/usb/IOUSBLib.h>

int main(int argc, char **argv)
{
	if (argc != 3) {
		fprintf(stderr, "usage: %s <vendor hex> <product hex>\n", argv[0]);
		return 2;
	}
	SInt32 vid = (SInt32)strtol(argv[1], NULL, 16), pid = (SInt32)strtol(argv[2], NULL, 16);
	CFMutableDictionaryRef m = IOServiceMatching(kIOUSBDeviceClassName);
	CFNumberRef v = CFNumberCreate(NULL, kCFNumberSInt32Type, &vid);
	CFNumberRef p = CFNumberCreate(NULL, kCFNumberSInt32Type, &pid);
	CFDictionarySetValue(m, CFSTR(kUSBVendorID), v);
	CFDictionarySetValue(m, CFSTR(kUSBProductID), p);
	io_iterator_t it;
	if (IOServiceGetMatchingServices(kIOMainPortDefault, m, &it) != KERN_SUCCESS) {
		fprintf(stderr, "cannot look for USB devices\n");
		return 1;
	}
	int found = 0, done = 0;
	io_service_t dev;
	while ((dev = IOIteratorNext(it))) {
		IOCFPlugInInterface **plug = NULL;
		IOUSBDeviceInterface187 **d = NULL;
		SInt32 score;
		found++;
		kern_return_t kr = IOCreatePlugInInterfaceForService(dev, kIOUSBDeviceUserClientTypeID,
								      kIOCFPlugInInterfaceID, &plug, &score);
		IOObjectRelease(dev);
		if (kr != KERN_SUCCESS || !plug) {
			fprintf(stderr, "no access to the device (0x%x)\n", kr);
			continue;
		}
		(*plug)->QueryInterface(plug, CFUUIDGetUUIDBytes(kIOUSBDeviceInterfaceID187), (LPVOID *)&d);
		(*plug)->Release(plug);
		if (!d)
			continue;
		kr = (*d)->USBDeviceOpen(d);
		if (kr != kIOReturnSuccess)
			kr = (*d)->USBDeviceOpenSeize(d);
		printf("open: 0x%x\n", kr);
		kr = (*d)->USBDeviceReEnumerate(d, 0);
		printf("re-enumerate: 0x%x\n", kr);
		if (kr == kIOReturnSuccess)
			done++;
		(*d)->USBDeviceClose(d);
		(*d)->Release(d);
	}
	if (!found)
		fprintf(stderr, "no such device on USB\n");
	return done ? 0 : 1;
}
