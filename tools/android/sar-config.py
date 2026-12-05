#!/usr/bin/env python3
"""MyeOS Android: the OnePlus 7 Pro 5G's SAR sensor settings, in the file the sensor DSP reads.

The vendor files come from the 4G model (vendor/oneplus/guacamole). Its msmnile_sx932x.json is Qualcomm's
reference: the SX932X SAR chip at I2C address 0x28 with IRQ 119 and one supply. The GM1920's chip is at 0x2C
with IRQ 87 and two supplies: the phone's own stock msmnile_sx932x.json says so, and with those values the
sensor DSP finds the chip (on MyeOS Linux, which uses the stock files). The 4G vendor files do carry the same
values, in msmnile_sx932x_op.json under the name "sx932x_op_0_platform", which this sensor firmware
(SLPI.HY.2.2-00083) never reads. With the reference values Android has no SAR sensor at all, and its sensors
service can wait 3 s at every start for one that shows up briefly and goes again.

This writes msmnile_sx932x.json from msmnile_sx932x_op.json with the group named "sx932x_0_platform": the
stock file's content. The items whose value differs from the reference, or that it lacks, are given version 1
instead of 0, so
the sensor DSP replaces the values it already stored on persist (its registry keeps an item until a config
brings a higher version). Edits the text, keeping the vendor's layout; nothing of the vendor files is in
MyeOS's repository. Run by build.sh on the vendor directory; does nothing if the file is already written.

    sar-config.py DIR      (DIR: vendor/oneplus/guacamole/proprietary/vendor/etc/sensors/config)
"""
import json
import os
import re
import sys

GROUP = "sx932x_0_platform"
OP_GROUP = "sx932x_op_0_platform"
# what the GM1920's stock file has (the reference file has 40, 119, 0, 1)
EXPECTED = {"slave_config": "44", "dri_irq_num": "87", "irq_pull_type": "3", "num_rail": "2"}


def items(doc, group):
    """{item: (ver, data)} of a group's .config"""
    cfg = doc[group][".config"]
    return {k: (v["ver"], v["data"]) for k, v in cfg.items() if isinstance(v, dict) and "data" in v}


def main(d):
    ref_path = os.path.join(d, "msmnile_sx932x.json")
    op_path = os.path.join(d, "msmnile_sx932x_op.json")
    ref_text = open(ref_path).read()
    ref = json.loads(ref_text)
    op_text = open(op_path).read()
    op = json.loads(op_text)

    if GROUP in ref and all(items(ref, GROUP).get(k, (0, None))[1] == v for k, v in EXPECTED.items()):
        print("sar-config: msmnile_sx932x.json already has the GM1920's values")
        return 0
    if GROUP not in ref or OP_GROUP not in op:
        sys.exit("sar-config: unexpected msmnile_sx932x.json or _op.json (no %s / %s)" % (GROUP, OP_GROUP))
    old, new = items(ref, GROUP), items(op, OP_GROUP)
    for k, v in EXPECTED.items():
        if new.get(k, (0, None))[1] != v:
            sys.exit("sar-config: msmnile_sx932x_op.json has %s=%s, not %s" % (k, new.get(k), v))

    if op_text.count('"%s"' % OP_GROUP) != 1:
        sys.exit("sar-config: %s named more than once" % OP_GROUP)
    text = op_text.replace('"%s"' % OP_GROUP, '"%s"' % GROUP)
    bumped = []
    for k, (ver, data) in sorted(new.items()):
        if old.get(k, (None, None))[1] == data:
            continue
        pat = re.compile(r'("%s"\s*:\s*\{\s*"type"\s*:\s*"[^"]*"\s*,\s*"ver"\s*:\s*")%s(")' % (re.escape(k), re.escape(ver)))
        text, n = pat.subn(lambda m: m.group(1) + str(int(ver) + 1) + m.group(2), text)
        if n != 1:
            sys.exit("sar-config: could not set the version of %s (%d matches)" % (k, n))
        bumped.append("%s %s->%s" % (k, old.get(k, (None, "none"))[1], data))

    doc = json.loads(text)                      # still valid JSON, and says what it should
    got = items(doc, GROUP)
    assert all(got[k][1] == v for k, v in EXPECTED.items()) and doc["config"] == op["config"]
    with open(ref_path + ".new", "w") as f:
        f.write(text)
    os.replace(ref_path + ".new", ref_path)
    print("sar-config: msmnile_sx932x.json written from the _op file: " + ", ".join(bumped))
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
