// Checks call-screen-logic.js. Runs under gjs and under node:
//   gjs -m test-call-screen.js        node test-call-screen.js
import {CallState, decide} from './call-screen-logic.js';

const out = typeof print === 'function' ? print : console.log;
let fails = 0;
let count = 0;

function check(name, got, want) {
    count++;
    const a = JSON.stringify(got);
    const b = JSON.stringify(want);
    if (a !== b) {
        fails++;
        out(`FAIL: ${name}: got ${a}, expected ${b}`);
    }
}

const base = {states: [], speaker: false, near: false, woken: false, blanked: false};
const S = CallState;

check('no call: nothing', decide(base), {inCall: false, watch: false, off: false});
check('a call that ended and is still listed: nothing',
    decide({...base, states: [S.TERMINATED], near: true}), {inCall: false, watch: false, off: false});
check('a call in an unknown state: nothing',
    decide({...base, states: [S.UNKNOWN]}), {inCall: false, watch: false, off: false});

check('ringing in: the screen stays on, the sensor is not asked',
    decide({...base, states: [S.RINGING_IN], near: true}), {inCall: true, watch: false, off: false});
check('a second call waiting alone: as ringing in',
    decide({...base, states: [S.WAITING], near: true}), {inCall: true, watch: false, off: false});

for (const [name, s] of [['dialling', S.DIALING], ['ringing out', S.RINGING_OUT], ['up', S.ACTIVE], ['held', S.HELD]]) {
    check(`${name}, away from the ear: on, sensor wanted`,
        decide({...base, states: [s]}), {inCall: true, watch: true, off: false});
    check(`${name}, at the ear: off`,
        decide({...base, states: [s], near: true}), {inCall: true, watch: true, off: true});
}

check('on the loudspeaker: stays on whatever covers the sensor, and the sensor is let go',
    decide({...base, states: [S.ACTIVE], speaker: true, near: true}), {inCall: true, watch: false, off: false});
check('woken by hand at the ear: stays on',
    decide({...base, states: [S.ACTIVE], near: true, woken: true}), {inCall: true, watch: true, off: false});
check('switched off by hand: the sensor no longer decides',
    decide({...base, states: [S.ACTIVE], near: false, blanked: true}), {inCall: true, watch: false, off: false});
check('a call up and another ringing in: as a call that is up',
    decide({...base, states: [S.ACTIVE, S.RINGING_IN], near: true}), {inCall: true, watch: true, off: true});
check('an ended call beside one that is up: the ended one does not count',
    decide({...base, states: [S.TERMINATED, S.ACTIVE]}), {inCall: true, watch: true, off: false});
check('the speaker without a call: nothing',
    decide({...base, speaker: true, near: true}), {inCall: false, watch: false, off: false});

out(`call-screen logic: ${count - fails} of ${count} passed`);
if (fails) {
    if (typeof imports !== 'undefined')
        imports.system.exit(1);
    else
        process.exit(1);
}
