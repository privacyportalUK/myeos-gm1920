#!/bin/bash
# prun <local-script> : copy to phone and run with sudo sh
scp -q -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR "$1" user@172.16.42.1:/tmp/_r.sh && p "sudo sh /tmp/_r.sh"
