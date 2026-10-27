#NOTE: This ONLY works for Windows atm

#Whether Monika can use notifications or not
default persistent._mas_enable_notifications = False

#Whether notification sounds are enabled or not
default persistent._mas_notification_sounds = True

#Whether Monika can see your active window or not
default persistent._mas_windowreacts_windowreacts_enabled = False

#Persistent windowreacts db
default persistent._mas_windowreacts_database = dict()

#A global list of events we DO NOT want to unlock on a new session
default persistent._mas_windowreacts_no_unlock_list = list()

#A dict of locations where notifs are used, and if they're enabled for said location
default persistent._mas_windowreacts_notif_filters = dict()

init -10 python in mas_windowreacts:
    #We need this in case we cannot get access to the libs, so everything can still run
    can_show_notifs = True

    #If we don't have access to the required libs to do windowreact related things
    can_do_windowreacts = True

    #The windowreacts db
    windowreact_db = {}

    #Group list, to populate the menu screen
    #NOTE: We do this so that we don't have to try to get a notification
    #In order for it to show up in the menu and in the dict
    _groups_list = [
        "Topic Alerts",
        "Window Reactions",
    ]

init python in mas_windowutils:
    import os

    import store
    from store import mas_utils
    #The initial setup

    # The window object, used on Linux systems, otherwise always None
    MAS_WINDOW = None

    #We can only do this on windows
    if renpy.windows:
        #We need to extend the sys path to see our packages
        import sys
        sys.path.append(renpy.config.gamedir + '\\python-packages\\')

        #We try/catch/except to make sure the game can run if load fails here
        try:
            #Going to import win32gui for use in destroying notifs
            import win32gui
            #Import win32api so we know if we can or cannot use notifs
            import win32api

            #Since importing the required libs was successful, we can move onto importing and initializing a balloontip
            import balloontip

            #And finally, import the internal functions to make getting window handle easier
            from win32gui import GetWindowText, GetForegroundWindow

            #Now we initialize the notification class
            __tip = balloontip.WindowsBalloonTip()

            #Now we set the hwnd of this temporarily
            __tip.hwnd = None

        except Exception as e:
            #If we fail to import, then we're going to have to make sure nothing can run.
            store.mas_windowreacts.can_show_notifs = False
            store.mas_windowreacts.can_do_windowreacts = False

            #Log this
            store.mas_utils.mas_log.warning(
                "win32api/win32gui failed to be imported, disabling notifications: {}".format(e)
            )

    elif renpy.android:
        # Android Platform Native Support
        store.mas_windowreacts.can_show_notifs = True
        store.mas_windowreacts.can_do_windowreacts = True

    elif renpy.linux:
        #Get session type
        session_type = os.environ.get("XDG_SESSION_TYPE")

        #Wayland is not supported, disable wrs
        if session_type == "wayland":
            store.mas_windowreacts.can_show_notifs = False
            store.mas_windowreacts.can_do_windowreacts = False
            store.mas_utils.mas_log.warning("Wayland is not yet supported, disabling notifications.")

        #X11 however is fine
        elif session_type == "x11":
            try:
                import Xlib

                from Xlib.display import Display
                from Xlib.error import BadWindow, XError

                __display = Display()
                __root = __display.screen().root

            except Exception as e:
                store.mas_windowreacts.can_show_notifs = False
                store.mas_windowreacts.can_do_windowreacts = False

                store.mas_utils.mas_log.warning(
                    "Xlib failed to be imported, disabling notifications: {}".format(e)
                )

        else:
            store.mas_windowreacts.can_show_notifs = False
            store.mas_windowreacts.can_do_windowreacts = False

            store.mas_utils.mas_log.warning("Cannot detect current session type, disabling notifications.")

    else:
        store.mas_windowreacts.can_do_windowreacts = False


    class MASWindowFoundException(Exception):
        """
        Custom exception class to flag a window found during a window enum

        Has the hwnd as a property
        """
        def __init__(self, hwnd):
            self.hwnd = hwnd

        def __str__(self):
            return self.hwnd

    #Fallback Const Defintion
    DEF_MOUSE_POS_RETURN = (0, 0)

    ##Now, we start defining OS specific functions which we can set to a var for proper cross platform on a single func
    #Firstly, the internal helper functions
    def __getActiveWindowObj_Linux():
        """
        Gets the active window object

        OUT:
            Xlib.display.Window, or None if errors occur (or not possible to get window obj)
        """
        #If not possible to get active window, we'll just return None
        if not store.mas_windowreacts.can_do_windowreacts:
            return None

        NET_ACTIVE_WINDOW = __display.intern_atom("_NET_ACTIVE_WINDOW")

        # Perform nullchecks on property getters, just in case.
        active_winid_prop = __root.get_full_property(NET_ACTIVE_WINDOW, 0)

        if active_winid_prop is None:
            return None

        active_winid = active_winid_prop.value[0]

        try:
            return __display.create_resource_object("window", active_winid)
        except XError as e:
            mas_utils.mas_log.error("Failed to get active window object: {}".format(e))
            return None

    def __getMASWindowLinux():
        """
        Funtion to get the MAS window on Linux systems

        OUT:
            Xlib.display.Window representing the MAS window

        ASSUMES: OS IS LINUX (renpy.linux)
        """
        #If not possible to get MAS window, we'll just return None
        if not store.mas_windowreacts.can_do_windowreacts:
            return None

        NET_CLIENT_LIST_ATOM = __display.intern_atom('_NET_CLIENT_LIST', False)

        try:
            prop = __root.get_full_property(NET_CLIENT_LIST_ATOM, 0)
            # Apparently x-window can return None here, the reason is unknown to me,
            # but we can just sanity check it, per #9421
            if prop is None:
                return

            winid_list = prop.value
            for winid in winid_list:
                win = __display.create_resource_object("window", winid)
                transient_for = win.get_wm_transient_for()
                winname = win.get_wm_name()

                if transient_for is None and winname and store.mas_getWindowTitle() == winname:
                    return win

        except XError as e:
            mas_utils.mas_log.error("Failed to get MAS window object: {}".format(e))
            return None

    def __getMASWindowHWND():
        """
        Gets the hWnd of the MAS window

        NOTE: Windows ONLY

        OUT:
            int - represents the hWnd of the MAS window
        """
        #Verify we can actually do this before doing anything
        if not store.mas_windowreacts.can_do_windowreacts:
            return None

        def checkMASWindow(hwnd, lParam):
            """
            Internal function to identify the MAS window. Raises an exception when found to allow the main func to return
            """
            if store.mas_getWindowTitle() == win32gui.GetWindowText(hwnd):
                raise MASWindowFoundException(hwnd)

        try:
            win32gui.EnumWindows(checkMASWindow, None)

        except MASWindowFoundException as e:
            return e.hwnd

        mas_utils.mas_log.error("Failed to get MAS window hwnd")
        return None

    def __getAbsoluteGeometry(win):
        """
        Returns the (x, y, height, width) of a window relative to the top-left
        of the screen.

        IN:
            win - Xlib.display.Window object representing the window we wish to get absolute geometry of

        OUT:
            tuple, (x, y, width, height) if possible, otherwise None
        """
        #If win is None, then we should just return a None here
        if win is None:
            # This handles some odd issues with setting window on Linux
            win = _setMASWindow()
            if win is None:
                return None

        try:
            geom = win.get_geometry()
            (x, y) = (geom.x, geom.y)

            while True:
                parent = win.query_tree().parent
                pgeom = parent.get_geometry()
                x += pgeom.x
                y += pgeom.y
                if parent.id == __root.id:
                    break
                win = parent

            return (x, y, geom.width, geom.height)

        except Xlib.error.BadDrawable:
            #In the case of a bad drawable, we'll try to re-get the MAS window to get a good one
            _setMASWindow()

        except XError as e:
            mas_utils.mas_log.error("Failed to get window geometry: {}".format(e))

        return None

    def _setMASWindow():
        """
        Sets the MAS_WINDOW global on Linux systems

        OUT:
            the window object
        """
        global MAS_WINDOW

        if renpy.linux:
            MAS_WINDOW = __getMASWindowLinux()

        else:
            MAS_WINDOW = None

        return MAS_WINDOW

    #Next, the active window handle getters
    def _getActiveWindowHandle_Windows():
        """
        Funtion to get the active window on Windows systems

        OUT:
            string representing the active window handle

        ASSUMES: OS IS WINDOWS (renpy.windows)
        """
        return unicode(GetWindowText(GetForegroundWindow()))

    def _getActiveWindowHandle_Linux():
        """
        Funtion to get the active window on Linux systems

        OUT:
            string representing the active window handle

        ASSUMES: OS IS LINUX (renpy.linux)
        """
        NET_WM_NAME = __display.intern_atom("_NET_WM_NAME")
        active_winobj = __getActiveWindowObj_Linux()

        if active_winobj is None:
            return ""

        try:
            # Subsequent method calls might raise BadWindow exception if active_winid refers to nonexistent window.
            active_winname_prop = active_winobj.get_full_property(NET_WM_NAME, 0)

            if active_winname_prop is not None:
                active_winname = unicode(active_winname_prop.value, encoding = "utf-8")
                return active_winname.replace("\n", "")

            else:
                return ""

        except BadWindow:
            return ""

        except XError as e:
            mas_utils.mas_log.error("Failed to get active window handle: {}".format(e))

        return ""

    def _getActiveWindowHandle_Android():
        """
        Gets the active foreground package on Android via AwarenessService JNI

        NOTE: Only works while MAS is in PiP or a floating/split window.
        In fullscreen the player is looking at MAS, so there's no other app to react to.
        """
        if not renpy.android:
            return u""

        try:
            from jnius import autoclass
            try:
                PythonActivity = autoclass("org.renpy.android.PythonSDLActivity")
            except Exception:
                PythonActivity = autoclass("org.renpy.android.PythonActivity")

            activity = PythonActivity.mActivity
            if activity is None:
                return u""

            #isInMultiWindowMode also covers MIUI floating windows (freeform)
            if not (activity.isInPictureInPictureMode() or activity.isInMultiWindowMode()):
                return u""

            AwarenessService = autoclass("com.tec.monikaafterstory.AwarenessService")
            pkg = AwarenessService.getForegroundPackage(activity)
            return unicode(pkg) if pkg else u""
        except Exception as e:
            return u""

    def _getActiveWindowHandle_OSX():
        """
        Gets the active window on macOS

        NOTE: This currently just returns an empty string, this is because we do not have active window detection
        for MacOS
        """
        return ""

    #Notif show internals
    def _tryShowNotification_Windows(title, body):
        """
        Tries to push a notification to the notification center on Windows.
        If it can't it should fail silently to the user.

        IN:
            title - notification title
            body - notification body

        OUT:
            bool. True if the notification was successfully sent, False otherwise
        """
        # The Windows way, notif_success is adjusted if need be
        notif_success = __tip.showWindow(title, body)

        #We need the IDs of the notifs to delete them from the tray
        store.destroy_list.append(__tip.hwnd)
        return notif_success

    def _tryShowNotification_Linux(title, body):
        """
        Tries to push a notification to the notification center on Linux.
        If it can't it should fail silently to the user.

        IN:
            title - notification title
            body - notification body

        OUT:
            bool - True, representing the notification's success
        """
        # Single quotes have to be escaped.
        # Since single quoting in POSIX shell doesn't allow escaping,
        # we have to close the quotation, insert a literal single quote and reopen the quotation.
        body  = body.replace("'", "'\\''")
        title = title.replace("'", "'\\''") # better safe than sorry
        os.system("notify-send '{0}' '{1}' -a 'Monika' -u low".format(title, body))
        return True

    def _resolveNotifImagePath(image_path):
        """
        Resolves a notification image path relative to the Monika After Story folder

        IN:
            image_path - path relative to the Monika After Story folder
                (e.g. "game/Submods/my_submod/notif/monika.png")

        OUT:
            absolute path to the image, or None if it's invalid, missing,
            or outside the Monika After Story folder
        """
        if not image_path:
            return None

        rel_path = unicode(image_path).strip().replace("\\", "/")
        #Only relative paths are allowed
        if not rel_path or os.path.isabs(rel_path):
            return None

        base_dir = os.path.realpath(renpy.config.basedir)
        full_path = os.path.realpath(os.path.join(base_dir, rel_path))

        #Make sure we didn't escape the Monika After Story folder (e.g. with "..")
        if not full_path.startswith(base_dir + os.sep):
            return None

        if not os.path.isfile(full_path):
            return None

        return full_path

    def _tryShowNotification_Android(title, body, image_path=None):
        """
        Pushes a native Android notification via NotificationHelper.

        IN:
            title - notification title
            body - notification body
            image_path - optional avatar image, relative to the Monika After Story folder.
                If missing or invalid, the app logo is used
                (Default: None)

        OUT:
            bool. True if the notification was successfully sent, False otherwise
        """
        if not renpy.android:
            return False
        try:
            from jnius import autoclass
            try:
                PythonActivity = autoclass("org.renpy.android.PythonSDLActivity")
            except Exception:
                PythonActivity = autoclass("org.renpy.android.PythonActivity")

            NotificationHelper = autoclass("com.tec.monikaafterstory.NotificationHelper")

            img = _resolveNotifImagePath(image_path)
            return bool(NotificationHelper.showImmediateNotification(PythonActivity.mActivity, unicode(title), unicode(body), img))
        except Exception as e:
            return False

    #START: Android notification scheduling
    #Job tags, shared with NotificationHelper.java (it picks channel/category from them)
    ANDROID_TAG_FAREWELL = "mas_farewell"
    ANDROID_TAG_WRS = "mas_wrs"
    ANDROID_TAG_HOLIDAY_PREFIX = "mas_holiday_"
    ANDROID_TAG_ALARM_SUFFIX = "#alarm"

    #SharedPreferences where we keep track of the scheduled holidays
    ANDROID_NOTIF_PREFS = "mas_notif_prefs"
    ANDROID_NOTIF_PREFS_HOLIDAYS = "scheduled_holidays"

    #SharedPreferences read by the Java side (language and Monika's name)
    ANDROID_SETTINGS_PREFS = "mas_awareness_prefs"

    def _getAndroidActivity():
        """
        Gets the current Android activity

        OUT:
            the activity, or None if we can't get it
        """
        from jnius import autoclass
        try:
            PythonActivity = autoclass("org.renpy.android.PythonSDLActivity")
        except Exception:
            PythonActivity = autoclass("org.renpy.android.PythonActivity")

        return PythonActivity.mActivity

    def _getAndroidReplyAction():
        """
        Gets the reply button for interactive notifications, in the current language

        OUT:
            string in the "Label|Hint" format used by NotificationHelper
        """
        return renpy.substitute(_("Reply|Write your reply..."))

    def _getAndroidFollowupsJSON(followup_messages):
        """
        Builds the follow-up messages for NotificationHelper

        IN:
            followup_messages - list of messages sent after the player replies

        OUT:
            JSON array string, or None if there are no follow-ups
        """
        if not followup_messages:
            return None

        import json
        return json.dumps([renpy.substitute(msg) for msg in followup_messages])

    def _tryShowInteractiveNotification_Android(title, body, image_path=None, followup_messages=None, followup_delay=0):
        """
        Pushes a native Android notification with a Reply button

        IN:
            title - notification title
            body - notification body
            image_path - optional avatar image, relative to the Monika After Story folder
                (Default: None)
            followup_messages - optional messages sent after the player replies
                (Default: None)
            followup_delay - seconds between the reply and each follow-up
                (Default: 0)

        OUT:
            bool. True if the notification was successfully sent, False otherwise
        """
        if not renpy.android:
            return False
        try:
            from jnius import autoclass
            NotificationHelper = autoclass("com.tec.monikaafterstory.NotificationHelper")

            return bool(NotificationHelper.showImmediateInteractiveNotification(
                _getAndroidActivity(),
                unicode(title),
                unicode(body),
                _getAndroidReplyAction(),
                _getAndroidFollowupsJSON(followup_messages),
                int(followup_delay),
                ANDROID_TAG_WRS,
                _resolveNotifImagePath(image_path)
            ))
        except Exception as e:
            mas_utils.mas_log.error("Failed to show interactive notification: {}".format(e))
            return False

    def _androidScheduleNotif(title, body, delay_seconds, tag, is_interactive=False, image_path=None, followup_messages=None, followup_delay=0):
        """
        Schedules a native Android notification (works even if MAS is closed)

        IN:
            title - notification title
            body - notification body
            delay_seconds - seconds from now until the notification is shown
            tag - job tag. Scheduling with a tag that's already pending replaces it
            is_interactive - whether the notification has a Reply button
                (Default: False)
            image_path - optional avatar image, relative to the Monika After Story folder
                (Default: None)
            followup_messages - optional messages sent after the player replies
                (Default: None)
            followup_delay - seconds between the reply and each follow-up
                (Default: 0)

        OUT:
            bool. True if the notification was scheduled, False otherwise
        """
        if not renpy.android:
            return False
        try:
            from jnius import autoclass
            NotificationHelper = autoclass("com.tec.monikaafterstory.NotificationHelper")

            NotificationHelper.scheduleWithWorkManager(
                _getAndroidActivity(),
                unicode(title),
                unicode(body),
                u"",
                _getAndroidReplyAction() if is_interactive else u"",
                int(delay_seconds),
                tag,
                True,
                True,
                _getAndroidFollowupsJSON(followup_messages) if is_interactive else None,
                int(followup_delay) if is_interactive else 0,
                _resolveNotifImagePath(image_path)
            )
            return True
        except Exception as e:
            mas_utils.mas_log.error("Failed to schedule notification '{}': {}".format(tag, e))
            return False

    def _androidCancelNotif(tag):
        """
        Cancels a scheduled Android notification. Does nothing if it isn't pending

        IN:
            tag - job tag used to schedule it
        """
        if not renpy.android:
            return
        try:
            from jnius import autoclass
            NotificationHelper = autoclass("com.tec.monikaafterstory.NotificationHelper")
            NotificationHelper.cancelScheduled(_getAndroidActivity(), tag)
        except Exception as e:
            mas_utils.mas_log.error("Failed to cancel notification '{}': {}".format(tag, e))

    def _androidGetPrefs(name):
        """
        Gets an Android SharedPreferences object

        IN:
            name - name of the SharedPreferences

        OUT:
            the SharedPreferences
        """
        #0 is Context.MODE_PRIVATE
        return _getAndroidActivity().getSharedPreferences(name, 0)

    def _androidLoadScheduledHolidays():
        """
        Loads the holidays we have scheduled

        OUT:
            dict of job tag -> date string ("YYYY-MM-DD")
        """
        try:
            import json
            data = _androidGetPrefs(ANDROID_NOTIF_PREFS).getString(ANDROID_NOTIF_PREFS_HOLIDAYS, "{}")
            scheduled = json.loads(data)
            #NOTE: no isinstance(scheduled, dict), in Ren'Py dict is RevertableDict and json returns a plain dict
            if hasattr(scheduled, "items"):
                return dict(scheduled)
        except Exception as e:
            mas_utils.mas_log.error("Failed to load scheduled holidays: {}".format(e))
        return dict()

    def _androidSaveScheduledHolidays(scheduled):
        """
        Saves the holidays we have scheduled

        IN:
            scheduled - dict of job tag -> date string ("YYYY-MM-DD")
        """
        try:
            import json
            editor = _androidGetPrefs(ANDROID_NOTIF_PREFS).edit()
            editor.putString(ANDROID_NOTIF_PREFS_HOLIDAYS, json.dumps(scheduled))
            editor.apply()
        except Exception as e:
            mas_utils.mas_log.error("Failed to save scheduled holidays: {}".format(e))

    def _androidSyncSettings():
        """
        Shares the current language and Monika's name with the Java side,
        so notifications built there (follow-ups) match the game
        """
        if not renpy.android:
            return
        try:
            from jnius import autoclass
            m_name = renpy.substitute("[m_name]")

            editor = _androidGetPrefs(ANDROID_SETTINGS_PREFS).edit()
            editor.putBoolean("is_spanish", renpy.game.preferences.language == "spanish")
            editor.putString("m_name", m_name)
            editor.apply()

            autoclass("com.tec.monikaafterstory.NotificationHelper").setMonikaNickname(m_name)
        except Exception as e:
            mas_utils.mas_log.error("Failed to sync notification settings: {}".format(e))

    def mas_android_is_pip_enabled():
        """
        Reads the PiP enabled state directly from the external file.
        Avoids polluting persistent.
        """
        try:
            import os
            data_file = "/storage/emulated/0/Monika After Story/log/.data"
            if os.path.exists(data_file):
                with open(data_file, "r") as f:
                    return f.read().strip() == "1"
        except Exception:
            pass
        return False

    def mas_android_toggle_pip(enabled):
        """
        Toggles persistent PiP mode on Android.
        Writes preference directly to the obscurity file and updates Activity parameters.
        """
        if not renpy.android:
            return
        try:
            import os
            from jnius import autoclass

            log_dir = "/storage/emulated/0/Monika After Story/log"
            if not os.path.exists(log_dir):
                os.makedirs(log_dir)

            data_file = os.path.join(log_dir, ".data")
            with open(data_file, "w") as f:
                f.write("1" if enabled else "0")

            try:
                PythonActivity = autoclass("org.renpy.android.PythonSDLActivity")
            except Exception:
                PythonActivity = autoclass("org.renpy.android.PythonActivity")

            try:
                PythonActivity.setPipEnabled(enabled)
            except Exception:
                pass

            CurrentActivity = PythonActivity.mActivity
            if CurrentActivity:
                try:
                    MASApp = autoclass("com.tec.monikaafterstory.MASApplication")
                    MASApp.setPipMode(CurrentActivity, enabled)
                except Exception:
                    pass

                _VERSION = autoclass('android.os.Build$VERSION')
                if _VERSION.SDK_INT >= 31:
                    Rational = autoclass('android.util.Rational')
                    PictureInPictureParamsBuilder = autoclass('android.app.PictureInPictureParams$Builder')
                    builder = PictureInPictureParamsBuilder()
                    builder.setAspectRatio(Rational(16, 9))
                    builder.setAutoEnterEnabled(enabled)
                    CurrentActivity.setPictureInPictureParams(builder.build())
        except Exception as e:
            mas_utils.mas_log.error("Error toggling PiP mode: {}".format(e))
        renpy.restart_interaction()

    def mas_android_sync_pip_mode():
        if mas_android_is_pip_enabled():
            mas_android_toggle_pip(True)
        else:
            mas_android_toggle_pip(False)

    try:
        if not hasattr(store.config, "start_callbacks"):
            store.config.start_callbacks = []
        if mas_android_sync_pip_mode not in store.config.start_callbacks:
            store.config.start_callbacks.append(mas_android_sync_pip_mode)
    except Exception:
        pass

    def mas_android_open_permissions():
        """
        Opens Android Settings for Usage Access (to allow Window Reactions).
        """
        if not renpy.android:
            return
        try:
            from jnius import autoclass
            try:
                PythonActivity = autoclass("org.renpy.android.PythonSDLActivity")
            except Exception:
                PythonActivity = autoclass("org.renpy.android.PythonActivity")

            AwarenessService = autoclass("com.tec.monikaafterstory.AwarenessService")
            AwarenessService.requestUsagePermission(PythonActivity.mActivity)
        except Exception as e:
            try:
                _Intent = autoclass('android.content.Intent')
                _Settings = autoclass('android.provider.Settings')
                intent = _Intent(_Settings.ACTION_USAGE_ACCESS_SETTINGS)
                intent.addFlags(_Intent.FLAG_ACTIVITY_NEW_TASK)
                PythonActivity.mActivity.startActivity(intent)
            except Exception as e2:
                mas_utils.mas_log.error("Error opening Android permissions: {}".format(e2))

    def _tryShowNotification_OSX(title, body):
        """
        Tries to push a notification to the notification center on macOS.
        If it can't it should fail silently to the user.

        IN:
            title - notification title
            body - notification body

        OUT:
            bool - True, representing the notification's success
        """
        os.system('osascript -e \'display notification "{0}" with title "{1}"\''.format(body, title))
        return True

    #Mouse Position related funcs
    def _getAbsoluteMousePos_Windows():
        """
        Returns an (x, y) co-ord tuple for the mouse position

        OUT:
            tuple representing the absolute position of the mouse
        """
        if store.mas_windowreacts.can_do_windowreacts:
            #Try except here because we may not have permissions to do so
            try:
                cur_pos = win32gui.GetCursorPos()
            except Exception:
                cur_pos = DEF_MOUSE_POS_RETURN

        else:
            cur_pos = DEF_MOUSE_POS_RETURN

        return cur_pos

    def _getAbsoluteMousePos_Linux():
        """
        Returns an (x, y) co-ord tuple represening the absolute mouse position
        """
        mouse_data = __root.query_pointer()._data
        return (mouse_data["root_x"], mouse_data["root_y"])

    #Window position related
    def _getMASWindowPos_Windows():
        """
        Gets the window position for MAS as a tuple of (left, top, right, bottom)

        OUT:
            tuple representing window geometry or None if the window's hWnd could not be found
        """
        hwnd = __getMASWindowHWND()

        if hwnd is None:
            return None

        rv = win32gui.GetWindowRect(hwnd)

        # win32gui may return incorrect geometry (-32k seems to be the limit),
        # in this case we return None
        if rv[0] <= -32000 and rv[1] <= -32000:
            return None

        return rv

    def _getMASWindowPos_Linux():
        """
        Returns (x1, y1, x2, y2) relative to the top-left of the screen.

        OUT:
            tuple representing (left, top, right, bottom) of the window bounds, or None if not possible to get
        """
        geom = __getAbsoluteGeometry(MAS_WINDOW)

        if geom is not None:
            return (
                geom[0],
                geom[1],
                geom[0] + geom[2],
                geom[1] + geom[3]
            )
        return None

    def getMousePosRelative():
        """
        Gets the mouse position relative to the MAS window.
        Returned as a set of coordinates (0, 0) being within the MAS window, (1, 0) being to the left, (0, 1) being above, etc.

        OUT:
            Tuple representing the location of the mouse relative to the MAS window in terms of coordinates
        """
        pos_tuple = getMASWindowPos()

        if pos_tuple is None:
            return (0, 0)

        left, top, right, bottom = pos_tuple

        mouse_x, mouse_y = getMousePos()
        # NOTE: This is so we get correct pos in fullscreen
        if mouse_x == 0:
            mouse_x = 1
        if mouse_y == 0:
            mouse_y = 1

        half_mas_window_width = (right - left)/2
        half_mas_window_height = (bottom - top)/2

        # Sanity check since we'll divide by these,
        # Can be zeros in some rare cases: #9088
        if half_mas_window_width == 0 or half_mas_window_height == 0:
            return (0, 0)

        mid_mas_window_x = left + half_mas_window_width
        mid_mas_window_y = top + half_mas_window_height

        mas_window_to_cursor_x_comp = mouse_x - mid_mas_window_x
        mas_window_to_cursor_y_comp = mouse_y - mid_mas_window_y

        #Divide to handle the middle case
        mas_window_to_cursor_x_comp = int(float(mas_window_to_cursor_x_comp)/half_mas_window_width)
        mas_window_to_cursor_y_comp = -int(float(mas_window_to_cursor_y_comp)/half_mas_window_height)

        #Now return the unit vector direction
        return (
            mas_window_to_cursor_x_comp/abs(mas_window_to_cursor_x_comp) if mas_window_to_cursor_x_comp else 0,
            mas_window_to_cursor_y_comp/abs(mas_window_to_cursor_y_comp) if mas_window_to_cursor_y_comp else 0
        )

    def isCursorInMASWindow():
        """
        Checks if the cursor is within the MAS window

        OUT:
            True if cursor is within the mas window (within x/y), False otherwise
            Also returns True if we cannot get window position
        """
        return getMousePosRelative() == (0, 0)

    def isCursorLeftOfMASWindow():
        """
        Checks if the cursor is to the left of the MAS window (must be explicitly to the left of the left window bound)

        OUT:
            True if cursor is to the left of the window, False otherwise
            Also returns False if we cannot get window position
        """
        return getMousePosRelative()[0] == -1

    def isCursorRightOfMASWindow():
        """
        Checks if the cursor is to the right of the MAS window (must be explicitly to the right of the right window bound)

        OUT:
            True if cursor is to the right of the window, False otherwise
            Also returns False if we cannot get window position
        """
        return getMousePosRelative()[0] == 1

    def isCursorAboveMASWindow():
        """
        Checks if the cursor is above the MAS window (must be explicitly above the window bound)

        OUT:
            True if cursor is above the window, False otherwise
            False as well if we're unable to get a window position
        """
        return getMousePosRelative()[1] == 1

    def isCursorBelowMASWindow():
        """
        Checks if the cursor is above the MAS window (must be explicitly above the window bound)

        OUT:
            True if cursor is above the window, False otherwise
            False as well if we're unable to get a window position
        """
        return getMousePosRelative()[1] == -1

    #Fallback functions because Mac
    def return_true():
        """
        Literally returns True
        """
        return True

    def return_false():
        """
        Literally returns False
        """
        return False

    #Finally, we set vars accordingly to use the appropriate functions without needing to run constant runtime checks
    if renpy.windows:
        _window_get = _getActiveWindowHandle_Windows
        _tryShowNotif = _tryShowNotification_Windows
        getMASWindowPos = _getMASWindowPos_Windows
        getMousePos = _getAbsoluteMousePos_Windows

    elif renpy.android:
        _window_get = _getActiveWindowHandle_Android
        _tryShowNotif = _tryShowNotification_Android
        getMASWindowPos = store.dummy
        getMousePos = store.dummy

        isCursorAboveMASWindow = return_false
        isCursorBelowMASWindow = return_false
        isCursorLeftOfMASWindow = return_false
        isCursorRightOfMASWindow = return_false
        isCursorInMASWindow = return_true

    else:
        if renpy.linux:
            _window_get = _getActiveWindowHandle_Linux
            _tryShowNotif = _tryShowNotification_Linux
            getMASWindowPos = _getMASWindowPos_Linux
            getMousePos = _getAbsoluteMousePos_Linux

        else:
            _window_get = _getActiveWindowHandle_OSX
            _tryShowNotif = _tryShowNotification_OSX

            #Because we have no method of testing on Mac, we'll use the dummy function for these
            getMASWindowPos = store.dummy
            getMousePos = store.dummy

            #Now make sure we don't use these functions so long as we can't validate Mac
            isCursorAboveMASWindow = return_false
            isCursorBelowMASWindow = return_false
            isCursorLeftOfMASWindow = return_false
            isCursorRightOfMASWindow = return_false
            isCursorInMASWindow = return_true

init python:
    #List of notif quips (used for topic alerts)
    #Windows/Linux
    mas_win_notif_quips = [
        "[player], I want to talk to you about something.",
        "Are you there, [player]?",
        "Can you come here for a second?",
        "[player], do you have a second?",
        "I have something to tell you, [player]!",
        "Do you have a minute, [player]?",
        "I've got something to talk about, [player]!",
    ]

    #OSX, since no active window detection
    mas_other_notif_quips = [
        "I've got something to talk about, [player]!",
        "I have something to tell you, [player]!",
        "Hey [player], I want to tell you something.",
        "Do you have a minute, [player]?",
    ]

    #List of hwnd IDs to destroy
    destroy_list = list()

    #START: Utility methods
    def mas_canCheckActiveWindow():
        """
        Checks if we can check the active window (simplifies conditionals)
        """
        return (
            store.mas_windowreacts.can_do_windowreacts
            and (persistent._mas_windowreacts_windowreacts_enabled or persistent._mas_enable_notifications)
        )

    def mas_getActiveWindowHandle():
        """
        Gets the active window name

        OUT:
            The active window handle if found. If it is not possible to get, we return an empty string

        NOTE: THIS SHOULD NEVER RETURN NONE
        """
        if mas_windowreacts.can_show_notifs and mas_canCheckActiveWindow():
            return store.mas_windowutils._window_get()
        return ""

    def mas_display_notif(title, body, group=None, skip_checks=False, image_path=None, is_interactive=False, followup_messages=None, followup_delay=0):
        """
        Notification creation method

        IN:
            title - Notification heading text
            body - A list of items which would go in the notif body (one is picked at random)
            group - Notification group (for checking if we have this enabled)
                (Default: None)
            skip_checks - Whether or not we skips checks
                (Default: False)
            image_path - Optional avatar image, relative to the Monika After Story folder (Android only)
                (Default: None)
            is_interactive - Whether the notification has a Reply button (Android only)
                (Default: False)
            followup_messages - Messages sent after the player replies, if interactive (Android only)
                (Default: None)
            followup_delay - Seconds between the reply and each follow-up (Android only)
                (Default: 0)
        OUT:
            bool indicating status (notif shown or not (by check))

        NOTE:
            We only show notifications if:
                1. We are able to show notifs
                2. MAS isn't the active window
                3. User allows them
                4. And if the notification group is enabled
                OR if we skip checks. BUT this should only be used for introductory or testing purposes.
        """

        #First we want to create this location in the dict, but don't add an extra location if we're skipping checks
        if persistent._mas_windowreacts_notif_filters.get(group) is None and not skip_checks:
            persistent._mas_windowreacts_notif_filters[group] = False

        if (
            skip_checks
            or (
                mas_windowreacts.can_show_notifs
                and ((renpy.windows and not mas_isFocused()) or not renpy.windows)
                and mas_notifsEnabledForGroup(group)
            )
        ):
            #Now we make the notif
            if renpy.android and is_interactive:
                notif_success = mas_windowutils._tryShowInteractiveNotification_Android(
                    renpy.substitute(title),
                    renpy.substitute(renpy.random.choice(body)),
                    image_path=image_path,
                    followup_messages=followup_messages,
                    followup_delay=followup_delay
                )
            elif renpy.android:
                notif_success = mas_windowutils._tryShowNotif(
                    renpy.substitute(title),
                    renpy.substitute(renpy.random.choice(body)),
                    image_path=image_path
                )
            else:
                notif_success = mas_windowutils._tryShowNotif(
                    renpy.substitute(title),
                    renpy.substitute(renpy.random.choice(body))
                )

            #Play the notif sound if we have that enabled and notif was successful
            #NOTE: On Android, NotificationHelper already handles the audio stream and channel sound
            if persistent._mas_notification_sounds and notif_success and not renpy.android:
                renpy.sound.play("mod_assets/sounds/effects/notif.wav")

            #Now we return true if notif was successful, false otherwise
            return notif_success
        return False

    #TODO: Remove this at some point | Alias for depreciation
    display_notif = mas_display_notif

    def mas_isFocused():
        """
        Checks if MAS is the focused window
        """
        #TODO: Mac vers (if possible)
        return store.mas_windowreacts.can_show_notifs and mas_getActiveWindowHandle() == store.mas_getWindowTitle()

    def mas_isInActiveWindow(regexp, active_window_handle=None):
        """
        Checks if ALL keywords are in the active window name

        IN:
            regexp:
                Regex pattern to identify the window, or a window react category.
                A category is a list whose first item is the regex used on PC, and the
                rest are the Android package names of the app
                (e.g. ["- YouTube", "com.google.android.youtube"])

            active_window_handle:
                String representing the handle of the active window
                (the foreground package on Android)
                If None, it's fetched
                (Default: None)
        """

        #Don't do work if we don't have to
        if not store.mas_windowreacts.can_show_notifs:
            return False

        #Otherwise, let's get the active window
        if active_window_handle is None:
            active_window_handle = mas_getActiveWindowHandle()

        if not active_window_handle:
            return False

        #NOTE: not isinstance(regexp, list), in Ren'Py list is RevertableList and a plain list wouldn't match
        if not isinstance(regexp, basestring):
            #On Android, the package names must match exactly
            if renpy.android:
                return active_window_handle in regexp[1:]

            regexp = regexp[0]

        #A plain regex has no package names, so it can't match anything on Android
        elif renpy.android:
            return False

        return bool(re.findall(regexp, active_window_handle))

    def mas_clearNotifs():
        """
        Clears all tray icons (also action center on win10)
        """
        if renpy.windows and store.mas_windowreacts.can_show_notifs:
            for index in range(len(destroy_list)-1,-1,-1):
                store.mas_windowutils.win32gui.DestroyWindow(destroy_list[index])
                destroy_list.pop(index)

    def mas_checkForWindowReacts():
        """
        Runs through events in the windowreact_db to see if we have a reaction, and if so, queue it
        """
        #Do not check anything if we're not supposed to
        if not persistent._mas_windowreacts_windowreacts_enabled or not store.mas_windowreacts.can_show_notifs:
            return

        active_window_handle = mas_getActiveWindowHandle()
        for ev_label, ev in mas_windowreacts.windowreact_db.iteritems():
            if (
                Event._filterEvent(ev, unlocked=True, aff=store.mas_curr_affection)
                and ev.checkConditional()
                and mas_isInActiveWindow(ev.category, active_window_handle)
                and ((not store.mas_globals.in_idle_mode) or (store.mas_globals.in_idle_mode and ev.show_in_idle))
                and mas_notifsEnabledForGroup(ev.rules.get("notif-group"))
            ):
                MASEventList.queue(ev_label)
                ev.unlocked = False

                #Add the blacklist
                if "no_unlock" in ev.rules:
                    mas_addBlacklistReact(ev_label)

    def mas_resetWindowReacts(excluded=persistent._mas_windowreacts_no_unlock_list):
        """
        Runs through events in the windowreact_db to unlock them
        IN:
            List of ev_labels to exclude from being unlocked
        """
        for ev_label, ev in mas_windowreacts.windowreact_db.iteritems():
            if ev_label not in excluded:
                ev.unlocked=True

    def mas_updateFilterDict():
        """
        Updates the filter dict with the groups in the groups list for the settings menu
        """
        for group in store.mas_windowreacts._groups_list:
            if persistent._mas_windowreacts_notif_filters.get(group) is None:
                persistent._mas_windowreacts_notif_filters[group] = False

    def mas_addBlacklistReact(ev_label):
        """
        Adds the given ev_label to the no unlock list
        IN:
            ev_label: eventlabel to add to the no unlock list
        """
        if renpy.has_label(ev_label) and ev_label not in persistent._mas_windowreacts_no_unlock_list:
            persistent._mas_windowreacts_no_unlock_list.append(ev_label)

    def mas_removeBlacklistReact(ev_label):
        """
        Removes the given ev_label to the no unlock list if exists
        IN:
            ev_label: eventlabel to remove from the no unlock list
        """
        if renpy.has_label(ev_label) and ev_label in persistent._mas_windowreacts_no_unlock_list:
            persistent._mas_windowreacts_no_unlock_list.remove(ev_label)

    def mas_notifsEnabledForGroup(group):
        """
        Checks if notifications are enabled, and if enabled for the specified group
        IN:
            group: notification group to check
        """
        return persistent._mas_enable_notifications and persistent._mas_windowreacts_notif_filters.get(group,False)

    def mas_unlockFailedWRS(ev_label=None):
        """
        Unlocks a wrs again provided that it showed, but failed to show (failed checks in the notif label)
        NOTE: This should only be used for wrs that are only a notification
        IN:
            ev_label: eventlabel of the wrs
        """
        if (
            ev_label
            and renpy.has_label(ev_label)
            and ev_label not in persistent._mas_windowreacts_no_unlock_list
        ):
            mas_unlockEVL(ev_label,"WRS")

    def mas_prepForReload():
        """
        Handles clearing wrs notifs and unregistering the wndclass to allow 'reload' to work properly

        ASSUMES: renpy.windows
        """
        if renpy.windows:
            store.mas_clearNotifs()
            if hasattr(store.mas_windowutils, "win32gui") and hasattr(__tip, "classAtom"):
                store.mas_windowutils.win32gui.UnregisterClass(__tip.classAtom, __tip.hinst)

    #START: Scheduled notifications (Android only, these do nothing on PC)
    #Max days in advance a holiday notification is scheduled
    MAS_HOLIDAY_NOTIF_WINDOW = datetime.timedelta(days=30)

    #Farewell label -> notification data
    mas_farewell_notif_db = dict()

    #Holiday id -> notification data
    mas_holiday_notif_db = dict()

    def mas_register_farewell_notification(
        farewell_label,
        messages,
        delay_seconds,
        is_interactive=False,
        image_path=None,
        followup_messages=None,
        followup_delay_seconds=0,
        alarm=False
    ):
        """
        Registers a notification sent some time after the player leaves with a farewell (Android only)

        IN:
            farewell_label - eventlabel of the farewell
            messages - list of messages (one is picked at random), or a dict of affection level -> list of messages.
                Affection levels: "broken", "distressed", "upset", "normal", "happy", "affectionate", "enamored", "love".
                Missing levels use "normal".
                Can also be a function that returns any of these (called when the notification is scheduled)
            delay_seconds - seconds after the farewell until the notification is shown,
                or a function that returns them (called when the player leaves)
            is_interactive - whether the notification has a Reply button
                (Default: False)
            image_path - optional avatar image, relative to the Monika After Story folder
                (Default: None)
            followup_messages - messages sent after the player replies, if interactive
                (Default: None)
            followup_delay_seconds - seconds between the reply and each follow-up
                (Default: 0)
            alarm - whether to show it as an alarm, so the system doesn't silence it while the phone sleeps.
                Use it for long absences (e.g. sleep, work)
                (Default: False)
        """
        mas_farewell_notif_db[farewell_label] = {
            "messages": messages,
            "delay_seconds": delay_seconds,
            "is_interactive": is_interactive,
            "image_path": image_path,
            "followup_messages": followup_messages,
            "followup_delay_seconds": followup_delay_seconds,
            "alarm": alarm,
        }

    def mas_register_holiday_notification(
        event_id,
        messages,
        month=None,
        day=None,
        hour=9,
        minute=0,
        date_func=None,
        is_interactive=False,
        image_path=None,
        followup_messages=None,
        followup_delay_seconds=0,
        alarm=False,
        allow_today=False
    ):
        """
        Registers a notification sent on a specific date (Android only)
        It's only sent if the player hasn't opened MAS that day before the notification time

        IN:
            event_id - unique id for this holiday
            messages - list of messages (one is picked at random), or a dict of affection level -> list of messages.
                Missing levels use "normal".
                Can also be a function that returns any of these (called when the notification is scheduled)
            month - month of the holiday (ignored if date_func is given)
                (Default: None)
            day - day of the holiday (ignored if date_func is given)
                (Default: None)
            hour - hour the notification is shown
                (Default: 9)
            minute - minute the notification is shown
                (Default: 0)
            date_func - function that returns the next date of the holiday (datetime.date or datetime.datetime),
                for holidays that depend on the player (e.g. birthdays, anniversaries). Can return None to skip it
                (Default: None)
            is_interactive - whether the notification has a Reply button
                (Default: False)
            image_path - optional avatar image, relative to the Monika After Story folder
                (Default: None)
            followup_messages - messages sent after the player replies, if interactive
                (Default: None)
            followup_delay_seconds - seconds between the reply and each follow-up
                (Default: 0)
            alarm - whether to show it as an alarm, so the system doesn't silence it while the phone sleeps
                (Default: False)
            allow_today - whether it can be scheduled for today, even though the player already opened MAS.
                Meant for testing
                (Default: False)
        """
        mas_holiday_notif_db[event_id] = {
            "messages": messages,
            "month": month,
            "day": day,
            "hour": hour,
            "minute": minute,
            "date_func": date_func,
            "is_interactive": is_interactive,
            "image_path": image_path,
            "followup_messages": followup_messages,
            "followup_delay_seconds": followup_delay_seconds,
            "alarm": alarm,
            "allow_today": allow_today,
        }

    def _mas_getNotifAffKey():
        """
        Gets the affection level key used by notification messages

        OUT:
            affection level key
        """
        if mas_isMoniBroken():
            return "broken"
        elif mas_isMoniDis():
            return "distressed"
        elif mas_isMoniUpset():
            return "upset"
        elif mas_isMoniHappy():
            return "happy"
        elif mas_isMoniAff():
            return "affectionate"
        elif mas_isMoniEnamored():
            return "enamored"
        elif mas_isMoniLove():
            return "love"
        return "normal"

    def _mas_pickNotifMessage(messages):
        """
        Picks a notification message

        IN:
            messages - list of messages, a dict of affection level -> list of messages,
                or a function that returns any of these

        OUT:
            the substituted message, or None if there are none for the current affection
        """
        if callable(messages):
            try:
                messages = messages()
            except Exception as e:
                mas_utils.mas_log.error("Notification messages function failed: {}".format(e))
                return None

        #NOTE: not isinstance(messages, dict), in Ren'Py dict is RevertableDict and a plain dict wouldn't match
        if hasattr(messages, "get"):
            messages = messages.get(_mas_getNotifAffKey()) or messages.get("normal")

        if not messages:
            return None

        return renpy.substitute(renpy.random.choice(messages))

    def _mas_getNotifTag(base_tag, alarm):
        """
        Gets the job tag for a scheduled notification

        IN:
            base_tag - tag without the alarm suffix
            alarm - whether it's an alarm notification

        OUT:
            the job tag
        """
        if alarm:
            return base_tag + mas_windowutils.ANDROID_TAG_ALARM_SUFFIX
        return base_tag

    def _mas_getNextHolidayDT(holiday_data, now):
        """
        Gets when the next notification for a holiday should be shown

        IN:
            holiday_data - holiday notification data
            now - current datetime

        OUT:
            datetime of the notification, or None if there isn't a valid one
        """
        hour = holiday_data["hour"]
        minute = holiday_data["minute"]

        if holiday_data["date_func"] is not None:
            try:
                next_date = holiday_data["date_func"]()
            except Exception as e:
                mas_utils.mas_log.error("Holiday notification date_func failed: {}".format(e))
                return None

            if next_date is None:
                return None

            #A datetime has a time, a date doesn't
            if hasattr(next_date, "hour"):
                return next_date

            return datetime.datetime.combine(next_date, datetime.time(hour, minute))

        month = holiday_data["month"]
        day = holiday_data["day"]
        if month is None or day is None:
            return None

        #Look up to 4 years ahead, so Feb 29 works too
        for year in range(now.year, now.year + 5):
            try:
                notif_dt = datetime.datetime(year, month, day, hour, minute)
            except ValueError:
                continue

            if notif_dt > now:
                return notif_dt

        return None

    def _mas_scheduleHolidayNotifs():
        """
        Schedules the notifications of the holidays coming up in the next MAS_HOLIDAY_NOTIF_WINDOW,
        and cancels the ones that are no longer registered.
        Today's holidays are skipped, since the player already opened MAS today
        """
        now = datetime.datetime.now()
        today = now.date()
        scheduled = mas_windowutils._androidLoadScheduledHolidays()
        wanted_tags = set()

        for event_id, holiday_data in mas_holiday_notif_db.iteritems():
            tag = _mas_getNotifTag(
                mas_windowutils.ANDROID_TAG_HOLIDAY_PREFIX + event_id,
                holiday_data["alarm"]
            )
            notif_dt = _mas_getNextHolidayDT(holiday_data, now)

            if (
                notif_dt is None
                or notif_dt <= now
                or (notif_dt.date() == today and not holiday_data["allow_today"])
                or notif_dt - now > MAS_HOLIDAY_NOTIF_WINDOW
            ):
                continue

            body = _mas_pickNotifMessage(holiday_data["messages"])
            if body is None:
                continue

            if mas_windowutils._androidScheduleNotif(
                renpy.substitute("[m_name]"),
                body,
                (notif_dt - now).total_seconds(),
                tag,
                is_interactive=holiday_data["is_interactive"],
                image_path=holiday_data["image_path"],
                followup_messages=holiday_data["followup_messages"],
                followup_delay=holiday_data["followup_delay_seconds"]
            ):
                scheduled[tag] = notif_dt.date().isoformat()
                wanted_tags.add(tag)

        #Cancel the holidays we no longer want (unregistered, moved or out of range)
        for tag in list(scheduled.keys()):
            if tag not in wanted_tags:
                mas_windowutils._androidCancelNotif(tag)
                scheduled.pop(tag)

        mas_windowutils._androidSaveScheduledHolidays(scheduled)

    def _mas_cancelHolidayNotifs(today_only=False):
        """
        Cancels the scheduled holiday notifications

        IN:
            today_only - if True, only cancels the ones for today (or earlier)
                (Default: False)
        """
        today = datetime.date.today().isoformat()
        scheduled = mas_windowutils._androidLoadScheduledHolidays()

        for tag, date_str in list(scheduled.items()):
            if not today_only or date_str <= today:
                mas_windowutils._androidCancelNotif(tag)
                scheduled.pop(tag)

        mas_windowutils._androidSaveScheduledHolidays(scheduled)

    def _mas_cancelFarewellNotifs():
        """
        Cancels the pending farewell notification (and its follow-ups), if any
        """
        mas_windowutils._androidCancelNotif(mas_windowutils.ANDROID_TAG_FAREWELL)
        mas_windowutils._androidCancelNotif(
            _mas_getNotifTag(mas_windowutils.ANDROID_TAG_FAREWELL, True)
        )

    def mas_onGameOpenNotifs():
        """
        Runs when MAS opens (Android only):
            - cancels the pending farewell notification, since the player is back
            - cancels today's holiday notifications, since the player already opened MAS today
            - schedules the upcoming holidays
        """
        if not renpy.android:
            return

        mas_windowutils._androidSyncSettings()
        _mas_cancelFarewellNotifs()

        if persistent._mas_enable_notifications:
            _mas_cancelHolidayNotifs(today_only=True)
            _mas_scheduleHolidayNotifs()

        else:
            _mas_cancelHolidayNotifs()

    def mas_onFarewellNotifs(farewell_label):
        """
        Runs when the player leaves with a farewell (Android only):
            - schedules the notification registered for that farewell, if any
            - schedules the upcoming holidays

        IN:
            farewell_label - eventlabel of the farewell the player used
        """
        if not renpy.android:
            return

        mas_windowutils._androidSyncSettings()
        _mas_cancelFarewellNotifs()

        if not persistent._mas_enable_notifications:
            _mas_cancelHolidayNotifs()
            return

        farewell_data = mas_farewell_notif_db.get(farewell_label)
        if farewell_data is not None:
            delay = farewell_data["delay_seconds"]
            if callable(delay):
                try:
                    delay = delay()
                except Exception as e:
                    mas_utils.mas_log.error("Farewell notification delay failed: {}".format(e))
                    delay = None

            body = _mas_pickNotifMessage(farewell_data["messages"])
            if delay is not None and delay > 0 and body is not None:
                mas_windowutils._androidScheduleNotif(
                    renpy.substitute("[m_name]"),
                    body,
                    delay,
                    _mas_getNotifTag(mas_windowutils.ANDROID_TAG_FAREWELL, farewell_data["alarm"]),
                    is_interactive=farewell_data["is_interactive"],
                    image_path=farewell_data["image_path"],
                    followup_messages=farewell_data["followup_messages"],
                    followup_delay=farewell_data["followup_delay_seconds"]
                )

        _mas_scheduleHolidayNotifs()
