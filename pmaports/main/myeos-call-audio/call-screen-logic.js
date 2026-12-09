// What the screen should do during a call, worked out from plain values, so
// that it can be checked without a shell or a phone (test-call-screen.js).
// call-screen-extension.js gathers the values and acts on the answer.

// ModemManager's states of a call (MMCallState)
export const CallState = {
    UNKNOWN: 0,
    DIALING: 1,
    RINGING_OUT: 2,
    RINGING_IN: 3,
    ACTIVE: 4,
    HELD: 5,
    WAITING: 6,
    TERMINATED: 7,
};

/**
 * @param {object} now
 * @param {number[]} now.states - the state of every call ModemManager has
 * @param {boolean} now.speaker - the call's sound is on the loudspeaker
 * @param {boolean} now.near - the phone is held as at an ear (ear-watch)
 * @param {boolean} now.woken - the owner switched the screen on by hand while
 *     the phone was at the ear, and it has not been taken away since
 * @param {boolean} now.blanked - the owner switched the screen off by hand
 *     during this call
 * @returns {{inCall: boolean, watch: boolean, off: boolean}}
 *     inCall: a call rings, is being made or is up: the screen does not
 *     turn off or lock for want of a touch, and the phone does not sleep
 *     (it may dim). watch: the ear is watched for. off: the screen
 *     is to be off because the phone is at the ear.
 */
export function decide({states, speaker, near, woken, blanked}) {
    const live = states.filter(s => s >= CallState.DIALING && s <= CallState.WAITING);
    const inCall = live.length > 0;
    // at the ear: a call that is being made or is up. One that only rings in
    // is looked at and answered on the screen.
    const talking = live.some(s => s !== CallState.RINGING_IN && s !== CallState.WAITING);
    // on the loudspeaker the phone lies on a table or is held in front of the
    // face, and holding it upright must not turn the screen off
    const watch = talking && !speaker && !blanked;
    const off = watch && near && !woken;
    return {inCall, watch, off};
}
