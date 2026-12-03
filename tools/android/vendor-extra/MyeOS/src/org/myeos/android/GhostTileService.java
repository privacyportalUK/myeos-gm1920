package org.myeos.android;

import android.app.ActivityManager;
import android.app.AlertDialog;
import android.content.pm.UserInfo;
import android.os.Handler;
import android.os.Looper;
import android.os.NewUserRequest;
import android.os.NewUserResponse;
import android.os.UserHandle;
import android.os.UserManager;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;
import android.util.Log;
import android.widget.Toast;

/**
 * Quick settings tile "Ghost": MyeOS Android's ghost mode, a blank user that leaves nothing behind.
 *
 * It is an ephemeral guest: Android removes it when another user is switched to and at every start, and
 * its file encryption keys are never stored, so what it wrote cannot be read back afterwards, even with the
 * phone in hand. A restart into MyeOS Linux, or switching the phone off, wipes it too. In the owner's user
 * the tile starts ghost mode (reusing the ghost if it is still there); in the ghost it leaves, back to the
 * owner. The framework overlay makes every guest ephemeral, so the lock screen's own guest is a ghost too.
 */
public class GhostTileService extends TileService {
    private static final String TAG = "MyeosGhost";

    private final Handler mMain = new Handler(Looper.getMainLooper());

    @Override
    public void onStartListening() {
        Tile t = getQsTile();
        if (t == null) {
            return;
        }
        boolean in = inGhost();
        t.setLabel(getString(R.string.ghost_tile));
        t.setSubtitle(getString(in ? R.string.ghost_subtitle_on : R.string.ghost_subtitle_off));
        t.setState(in ? Tile.STATE_ACTIVE : Tile.STATE_INACTIVE);
        t.updateTile();
    }

    private boolean inGhost() {
        UserManager um = getSystemService(UserManager.class);
        return um.isGuestUser() && um.isEphemeralUser();
    }

    @Override
    public void onClick() {
        final boolean leaving = inGhost();
        showDialog(new AlertDialog.Builder(this, android.R.style.Theme_DeviceDefault_Dialog_Alert)
                .setTitle(leaving ? R.string.ghost_leave_title : R.string.ghost_start_title)
                .setMessage(leaving ? R.string.ghost_leave_message : R.string.ghost_start_message)
                .setPositiveButton(leaving ? R.string.ghost_leave : R.string.ghost_start,
                        (d, w) -> {
                            if (leaving) {
                                leave();
                            } else {
                                start();
                            }
                        })
                .setNegativeButton(android.R.string.cancel, null)
                .create());
    }

    private void start() {
        final UserManager um = getSystemService(UserManager.class);
        final ActivityManager am = getSystemService(ActivityManager.class);
        new Thread(() -> {
            UserHandle ghost = null;
            String error = null;
            for (UserInfo u : um.getAliveUsers()) {
                if (!u.isGuest()) {
                    continue;
                }
                if (u.isEphemeral()) {
                    ghost = u.getUserHandle();
                } else {
                    // made before the overlay, or by hand: it keeps its data, so it is not a ghost
                    error = getString(R.string.ghost_guest_exists);
                }
            }
            if (ghost == null && error == null) {
                NewUserResponse r = um.createUser(new NewUserRequest.Builder()
                        .setName(getString(R.string.ghost_user_name))
                        .setUserType(UserManager.USER_TYPE_FULL_GUEST)
                        .setEphemeral()
                        .build());
                if (r.isSuccessful()) {
                    ghost = r.getUser();
                } else {
                    error = "createUser: " + r.getOperationResult();
                }
            }
            if (error == null && !am.switchUser(ghost)) {
                error = "switchUser refused";
            }
            if (error != null) {
                fail(R.string.ghost_start_failed, error);
            }
        }, "myeos-ghost").start();
    }

    private void leave() {
        ActivityManager am = getSystemService(ActivityManager.class);
        if (!am.switchUser(UserHandle.SYSTEM)) {
            fail(R.string.ghost_leave_failed, "switchUser refused");
        }
    }

    private void fail(int message, String why) {
        Log.e(TAG, getString(message, why));
        mMain.post(() -> Toast.makeText(this, getString(message, why), Toast.LENGTH_LONG).show());
    }
}
