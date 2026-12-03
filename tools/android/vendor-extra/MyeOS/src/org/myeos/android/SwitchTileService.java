package org.myeos.android;

import android.app.AlertDialog;
import android.os.Handler;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.os.SystemProperties;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;
import android.util.Log;
import android.widget.Toast;

import java.security.SecureRandom;

/**
 * Quick settings tile "MyeOS": restarts the phone into MyeOS Linux (slot A), after asking.
 *
 * The slot is changed by myeos-slot on the vendor partition, the same tool MyeOS Linux uses (Android's own
 * boot control would move the partition pairs that must stay on slot B, and refuses slot A on this phone).
 * init starts it when sys.myeos.slot.request is set (vendor/etc/init/myeos-slot.rc); this sets it to "a NONCE",
 * and it answers "ok NONCE" or "error NONCE: ..." in vendor.myeos.slot.result. Only after "ok" does this
 * restart the phone. (An app may not set vendor properties, nor clear the answer: hence the nonce.)
 */
public class SwitchTileService extends TileService {
    private static final String TAG = "MyeosSwitch";
    private static final String REQUEST = "sys.myeos.slot.request";
    private static final String RESULT = "vendor.myeos.slot.result";
    private static final long ANSWER_TIMEOUT_MS = 30_000;

    private final Handler mMain = new Handler(Looper.getMainLooper());
    private volatile boolean mSwitching;

    @Override
    public void onStartListening() {
        show();
    }

    private void show() {
        Tile t = getQsTile();
        if (t == null) {
            return;
        }
        t.setLabel(getString(R.string.switch_tile));
        t.setSubtitle(getString(mSwitching ? R.string.switch_working : R.string.switch_tile_subtitle));
        t.setState(mSwitching ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        t.updateTile();
    }

    @Override
    public void onClick() {
        if (mSwitching) {
            return;
        }
        showDialog(new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle(R.string.switch_title)
                .setMessage(R.string.switch_message)
                .setPositiveButton(R.string.switch_restart, (d, w) -> startSwitch())
                .setNegativeButton(android.R.string.cancel, null)
                .create());
    }

    private void startSwitch() {
        mSwitching = true;
        show();
        new Thread(() -> {
            final String nonce = Long.toString(new SecureRandom().nextLong() & Long.MAX_VALUE, 36);
            final String ok = "ok " + nonce;
            final String error = "error " + nonce + ": ";
            SystemProperties.set(REQUEST, "a " + nonce);
            String answer = "";
            long end = SystemClock.elapsedRealtime() + ANSWER_TIMEOUT_MS;
            while (!answer.equals(ok) && !answer.startsWith(error) && SystemClock.elapsedRealtime() < end) {
                SystemClock.sleep(100);
                answer = SystemProperties.get(RESULT, "");
            }
            if (answer.equals(ok)) {
                Log.i(TAG, "slot A is active; restarting into MyeOS");
                getSystemService(PowerManager.class).reboot(null);
                return;
            }
            final String why = answer.startsWith(error)
                    ? answer.substring(error.length()) : getString(R.string.switch_no_answer);
            Log.e(TAG, "switch to MyeOS failed: " + why);
            mMain.post(() -> {
                mSwitching = false;
                show();
                Toast.makeText(this, getString(R.string.switch_failed, why), Toast.LENGTH_LONG).show();
            });
        }, "myeos-switch").start();
    }
}
