"""All user-facing text, in Hebrew.

Kept in one place so the whole interface stays consistent and can be swapped
for another language later without touching the widgets.
"""
from __future__ import annotations


class Strings:
    # -- application --------------------------------------------------------
    app_name = "Musicolet"
    app_title = "Musicolet לווינדוס"
    author = "צול גאה"
    author_url = "https://tsoolgee.uk/"
    author_credit = "מאת צול גאה"
    author_tip = "האתר של צול גאה — tsoolgee.uk"
    beta_label = "בטא"
    beta_tip = "גרסת בטא {v} — לחיצה בודקת אם יצאה גרסה חדשה"

    # -- tabs ---------------------------------------------------------------
    tab_folders = "תיקיות"
    tab_albums = "אלבומים"
    tab_artists = "אמנים"
    tab_songs = "שירים"
    tab_genres = "סגנונות"
    tab_playlists = "רשימות השמעה"

    # -- top bar ------------------------------------------------------------
    search_placeholder = "חיפוש שירים, אלבומים, אמנים ותיקיות   (Ctrl+F)"
    tip_rescan = "סריקת מוזיקה חדשה (F5)"
    tip_equalizer = "אקולייזר (Ctrl+E)"
    tip_settings = "הגדרות (Ctrl+,)"

    # -- transport ----------------------------------------------------------
    nothing_playing = "לא מתנגן כלום"
    tip_shuffle = "ערבוב (S)"
    tip_prev = "הקודם (Ctrl+חץ שמאלה)"
    tip_play = "נגן / השהה (רווח)"
    tip_next = "הבא (Ctrl+חץ ימינה)"
    tip_prev_hold = "לחיצה: השיר הקודם\nלחיצה ארוכה: הרצה אחורה"
    tip_play_hold = "לחיצה: נגן או השהה\nלחיצה ארוכה: עצירה"
    tip_next_hold = "לחיצה: השיר הבא\nלחיצה ארוכה: הרצה קדימה"
    tip_rewind = "הרצה אחורה"
    tip_forward = "הרצה קדימה"
    tip_repeat = "חזרה (R)"
    tip_mute = "השתקה (M)"
    tip_now_playing = "מתנגן כעת (Ctrl+P)"
    tip_sleep = "טיימר שינה"
    tip_song_info = "פרטי השיר"
    tip_add_playlist = "הוספה לרשימת השמעה"
    repeat_off = "חזרה: כבויה"
    repeat_all = "חזרה: על כל התור"
    repeat_one = "חזרה: על השיר הזה"

    # -- generic ------------------------------------------------------------
    play = "נגן"
    shuffle = "ערבוב"
    add_to_queue = "הוספה לתור"
    more = "עוד"
    back = "חזרה"
    close = "סגירה"
    cancel = "ביטול"
    save = "שמירה"
    ok = "אישור"
    rename = "שינוי שם"
    delete = "מחיקה"
    songs_word = "שירים"
    song_word = "שיר"
    nothing_here = "אין כאן כלום"

    hours_minutes = "{h} שעות {m} דקות"
    minutes_only = "{m} דקות"

    @staticmethod
    def song_count(n: int) -> str:
        return "שיר אחד" if n == 1 else f"{n} שירים"

    # -- browse pages -------------------------------------------------------
    folders_title = "תיקיות"
    tip_include_subfolders = "כלול תיקיות משנה"
    including_subfolders = "כולל תיקיות משנה"
    open_in_explorer = "פתיחה בסייר הקבצים"
    play_all = "נגן הכול"
    shuffle_all = "ערבב הכול"
    sort = "מיון"
    sort_descending = "סדר יורד"
    sort_title = "כותרת"
    sort_artist = "אמן"
    sort_album = "אלבום"
    sort_year = "שנה"
    sort_added = "תאריך הוספה"
    sort_duration = "אורך"
    sort_plays = "מספר השמעות"
    sort_path = "נתיב הקובץ"
    no_music_yet = "עדיין אין מוזיקה במאגר.\nהוסיפו את תיקיות המוזיקה שלכם בהגדרות."
    no_music_found = "לא נמצאה מוזיקה"
    unknown_album = "אלבום לא ידוע"
    unknown_artist = "אמן לא ידוע"
    unknown_genre = "סגנון לא ידוע"
    albums_count = "{n} אלבומים"
    album_not_found = "האלבום לא נמצא"
    artist_not_found = "האמן לא נמצא"

    # -- playlists ----------------------------------------------------------
    new_playlist = "רשימה חדשה"
    import_m3u = "ייבוא m3u..."
    export_m3u = "ייצוא m3u..."
    auto_playlists = "רשימות אוטומטיות"
    your_playlists = "הרשימות שלי"
    no_playlists = "אין עדיין רשימות השמעה"
    recently_added = "נוספו לאחרונה"
    recently_played = "הושמעו לאחרונה"
    most_played = "הכי מושמעים"
    resume_later = "להמשיך בפעם אחרת"
    auto_playlist = "רשימה אוטומטית"
    playlist = "רשימת השמעה"
    playlist_name = "שם הרשימה"
    playlist_name_taken = "השם הזה כבר תפוס."
    delete_playlist_q = "למחוק את רשימת ההשמעה '{name}'?"
    rename_playlist = "שינוי שם לרשימה..."
    delete_playlist = "מחיקת הרשימה"
    exported_n = "יוצאו {n} שירים"
    imported_n = "יובאו {n} שירים"
    imported_missing = "יובאו {n} שירים, {m} לא נמצאו"
    import_nothing = "אף אחד מהקבצים האלה לא נמצא במאגר. הוסיפו קודם את התיקייה שלהם בהגדרות."
    add_all_to_playlist = "הוספת הכול לרשימת השמעה..."
    play_all_next = "נגן את הכול אחרי הנוכחי"
    edit_all_tags = "עריכת תגיות לכולם..."

    # -- queue --------------------------------------------------------------
    queue = "תור"
    queue_n = "תור {n}"
    queue_tab = "תור ({n})"
    lyrics = "מילים"
    in_queue = "{n} בתור"
    queue_empty = "התור ריק"
    queue_options = "אפשרויות תור"
    scroll_to_current = "גלילה לשיר הנוכחי"
    save_queue_as_playlist = "שמירת התור כרשימת השמעה..."
    rename_queue = "שינוי שם לתור הזה..."
    clear_queue = "ניקוי התור"
    switch_to_queue = "מעבר לתור הזה"
    clear = "ניקוי"
    queue_name_blank = "שם (ריק = ברירת מחדל)"
    saved_to_playlist = "{n} שירים נשמרו ל'{name}'"
    move_up = "הזזה למעלה"
    move_down = "הזזה למטה"
    added_next = "{n} יתנגנו אחרי הנוכחי"
    added_to = "{n} נוספו ל{name}"
    empty_word = "ריק"
    swipe_remove = "הסרה"
    no_lyrics = ("אין מילים לשיר הזה.\nאפשר להוסיף אותן בעורך התגיות, "
                 "או לשים קובץ lrc. ליד קובץ השמע.")

    # -- context menu -------------------------------------------------------
    ctx_play = "נגן"
    ctx_play_next = "נגן אחרי הנוכחי"
    ctx_add_to = "הוספה ל{name}"
    ctx_add_to_queue_menu = "הוספה לתור"
    ctx_add_playlist = "הוספה לרשימת השמעה..."
    ctx_remove_queue = "הסרה מהתור"
    ctx_remove_playlist = "הסרה מהרשימה"
    ctx_goto_album = "מעבר לאלבום"
    ctx_goto_artist = "מעבר לאמן"
    ctx_goto_folder = "מעבר לתיקייה"
    ctx_multi_select = "בחירה מרובה"
    ctx_edit_tags = "עריכת תגיות..."

    # -- multi-select mode --------------------------------------------------
    sel_count = "{n} נבחרו"
    sel_none_yet = "לא נבחר כלום"
    sel_all = "בחירת הכול"
    sel_clear = "ניקוי הבחירה"
    sel_between = "בחירת מה שביניהם"
    sel_invert = "היפוך הבחירה"
    sel_done = "סיום"
    sel_more = "פעולות על הנבחרים"
    ctx_song_info = "פרטי השיר"
    ctx_show_explorer = "הצגה בסייר הקבצים"
    ctx_copy_path = "העתקת הנתיב"
    ctx_delete = "מחיקה מהדיסק..."

    # -- search -------------------------------------------------------------
    search_hint = "הקלידו כדי לחפש במאגר"
    search_none = "אין תוצאות עבור “{q}”"
    search_summary = "{songs} שירים, {albums} אלבומים, {artists} אמנים עבור “{q}”"
    search_songs_n = "{n} שירים"

    # -- scanning -----------------------------------------------------------
    scanning = "סורק..."
    scanning_n = "סורק {done} מתוך {total}"
    library_updated = "המאגר עודכן: {details}"
    library_up_to_date = "המאגר מעודכן"
    scan_added = "{n} נוספו"
    scan_updated = "{n} עודכנו"
    scan_removed = "{n} הוסרו"
    scan_running = "כבר רצה סריקה"
    add_folder_first = "הוסיפו קודם תיקיית מוזיקה בהגדרות"
    first_run_q = "עדיין לא הוגדרה תיקיית מוזיקה.\n\nלבחור את התיקייה שבה נמצאת המוזיקה?"
    choose_music_folder = "בחירת תיקיית מוזיקה"

    # -- tray ---------------------------------------------------------------
    tray_play = "נגן / השהה"
    tray_next = "הבא"
    tray_prev = "הקודם"
    tray_show = "הצגת החלון"
    tray_quit = "יציאה"
    tray_hidden = "ממשיך לנגן במגש המערכת. לחיצה ימנית על הסמל כדי לצאת."

    # -- sleep timer --------------------------------------------------------
    sleep_title = "טיימר שינה"
    sleep_running = "פעיל - נותרו {m}:{s:02d}"
    sleep_stop_after = "עצירה בעוד"
    sleep_minutes = " דקות"
    sleep_finish_track = "לתת לשיר הנוכחי להסתיים"
    sleep_start = "הפעלה"
    sleep_cancel = "ביטול הטיימר"
    sleep_paused = "טיימר שינה: הושהה"
    sleep_stopped = "טיימר שינה: נעצר"
    sleep_left = "טיימר שינה - {m}:{s:02d}"

    # -- equalizer ----------------------------------------------------------
    eq_title = "אקולייזר"
    eq_enable = "הפעלת אקולייזר"
    eq_preset = "הגדרה מוכנה"
    eq_custom = "מותאם אישית"
    eq_preamp = "הגברה מקדימה"
    eq_reset = "איפוס"
    eq_speed = "מהירות נגינה"
    eq_no_support = ("מנוע השמע המובנה של Qt לא כולל אקולייזר.<br>"
                     "התקינו VLC יחד עם <b>python-vlc</b>, ואז החליפו את מנוע השמע "
                     "ל-VLC במסך ההגדרות כדי להפעיל את הפקדים האלה.")
    eq_no_vlc = "לא נמצא VLC במחשב הזה."
    eq_presets = {
        "Flat": "שטוח",
        "Bass boost": "הגברת בס",
        "Bass cut": "הפחתת בס",
        "Treble boost": "הגברת טרבל",
        "Vocal": "שירה",
        "Rock": "רוק",
        "Pop": "פופ",
        "Jazz": "ג'אז",
        "Classical": "קלאסי",
        "Dance": "דאנס",
        "Loudness": "עוצמה",
    }

    # -- tag editor ---------------------------------------------------------
    tags_title = "עריכת תגיות"
    tags_title_multi = "עריכת תגיות - {n} קבצים"
    tags_change_cover = "החלפת עטיפה..."
    tags_remove_cover = "הסרת העטיפה"
    tags_multi_note = "נבחרו {n} קבצים.\nשדות שיישארו ריקים לא ישתנו."
    tags_multiple_values = "(ערכים שונים - השאירו ריק כדי לא לשנות)"
    tags_choose_image = "בחירת תמונת עטיפה"
    tags_images_filter = "תמונות (*.jpg *.jpeg *.png *.webp *.bmp)"
    tags_write_failed = "חלק מהקבצים לא נכתבו"
    f_title = "כותרת"
    f_artist = "אמן"
    f_album = "אלבום"
    f_albumartist = "אמן האלבום"
    f_genre = "סגנון"
    f_composer = "מלחין"
    f_year = "שנה"
    f_track = "רצועה"
    f_disc = "דיסק"
    f_lyrics = "מילות השיר"

    # -- song info ----------------------------------------------------------
    info_title = "פרטי השיר"
    info_duration = "אורך"
    info_bitrate = "קצב סיביות"
    info_samplerate = "תדר דגימה"
    info_channels = "ערוצים"
    info_size = "גודל"
    info_plays = "השמעות"
    info_folder = "תיקייה"
    info_file = "קובץ"
    info_track_disc = "רצועה / דיסק"

    # -- playlist picker ----------------------------------------------------
    picker_title = "הוספה לרשימת השמעה"
    picker_new = "רשימה חדשה..."
    added_n_playlist = "{n} נוספו לרשימה"
    added_n_playlist_dup = "{n} נוספו לרשימה ({m} כבר היו שם)"

    # -- delete -------------------------------------------------------------
    delete_title = "מחיקת קבצים"
    delete_q = "למחוק לצמיתות {n} קבצים מהדיסק?\n\n{names}"
    delete_more = "\n... ועוד {n}"
    missing_file = "קובץ חסר: {name}"
    cannot_play = "לא ניתן לנגן את {name}"

    # -- settings -----------------------------------------------------------
    settings_title = "הגדרות"
    s_tab_library = "ספרייה"
    s_tab_appearance = "מראה"
    s_tab_playback = "נגינה"
    s_tab_about = "אודות"
    s_music_folders = "תיקיות מוזיקה"
    s_add_folder = "הוספת תיקייה..."
    s_remove = "הסרה"
    s_excluded = "תיקיות מוחרגות"
    s_exclude_folder = "החרגת תיקייה..."
    s_min_duration = "התעלמות מרצועות קצרות מ-"
    s_seconds = " שניות"
    s_scan_start = "סריקת מוזיקה חדשה בהפעלה"
    s_scan_changes = "סריקת שינויים"
    s_full_rescan = "סריקה מלאה מחדש"
    s_indexed = "{n} רצועות במאגר"
    s_storage = "מיקום הנתונים"
    s_storage_now = "כרגע: {path}"
    s_storage_portable_now = "נייד — לצד התוכנה"
    s_storage_roaming_now = "רגיל — בתיקיית המשתמש"
    s_storage_to_portable = "העברה לתיקייה שליד התוכנה"
    s_storage_to_roaming = "העברה לתיקיית המשתמש"
    s_storage_explain = ("נייד: הכול נשמר בתיקייה מוסתרת בשם DATA ליד קובץ ההרצה, "
                         "ואפשר להעביר את שניהם לדיסק-און-קי ולהמשיך בכל מחשב.")
    storage_moved = ("הנתונים הועתקו אל:\n{path}\n\n"
                     "הפעילו מחדש את התוכנה כדי להשתמש במיקום החדש.\n"
                     "המיקום הישן נשאר במקומו ולא נמחק.")
    storage_failed = "ההעברה נכשלה: {err}"

    s_theme = "ערכת נושא"
    s_accent = "צבע הדגשה"
    s_tray_close = "להמשיך לנגן במגש כשסוגרים את החלון"
    s_show_lyrics = "הצגת עמוד המילים במסך 'מתנגן כעת'"
    s_audio_engine = "מנוע שמע"
    s_engine_qt = "מובנה (Qt) - מומלץ"
    s_engine_vlc = "VLC - מוסיף אקולייזר"
    s_vlc_found = "נמצא VLC"
    s_vlc_missing = "לא נמצא VLC - התקינו VLC והריצו pip install python-vlc"
    s_queue_count = "מספר התורים"
    s_restart_note = "ייכנס לתוקף לאחר הפעלה מחדש."
    s_media_keys = "תגובה למקשי המדיה במקלדת"
    s_resume = "שחזור התור והמיקום בהפעלה"
    s_bookmark = "לזכור מיקום ברצועות ארוכות מ-"
    s_theme_restart = "הפעילו מחדש את התוכנה כדי לסיים את החלפת ערכת הנושא."
    s_appearance = "מראה"
    themes = {"dark": "כהה", "black": "שחור מלא", "light": "בהיר"}
    accents = {
        "Musicolet": "ירוק Musicolet",
        "Sunset": "כתום",
        "Amber": "ענבר",
        "Ocean": "כחול",
        "Violet": "סגול",
        "Rose": "ורוד",
        "Lime": "ליים",
        "Slate": "אפור",
    }

    # -- about --------------------------------------------------------------
    about_blurb = (
        "נגן מוזיקה לשולחן העבודה ברוח Musicolet: כמה תורי השמעה עצמאיים, "
        "עיון לפי תיקיות, רשימות השמעה, עורך תגיות - והכול לגמרי לא מקוון."
    )
    about_credit = "פותח על ידי {author}"
    about_independent = (
        "תוכנה עצמאית - אינה מזוהה עם Krosbits ואינה מכילה קוד מ-Musicolet לאנדרואיד."
    )
    about_library = "מאגר: {n} רצועות"
    about_data_folder = "תיקיית נתונים: {path}"

    # -- updates ------------------------------------------------------------
    m_update = "בדיקת עדכונים"
    update_title = "עדכון"
    update_checking = "בודק עדכונים..."
    update_none = "אתם על הגרסה העדכנית ({v})"
    update_found = "יש גרסה חדשה: {v}\nהגרסה שלכם: {c}"
    update_download = "הורדה והתקנה"
    update_later = "אחר כך"
    update_notes = "מה חדש"
    update_downloading = "מוריד... {done:.1f} מתוך {total:.1f} מ״ב"
    update_restart = "העדכון הורד. התוכנה תיסגר ותיפתח מחדש בגרסה החדשה."
    update_failed = "העדכון נכשל: {err}"
    update_check_failed = "לא ניתן לבדוק עדכונים: {err}"
    update_source_mode = ("עדכון אוטומטי עובד רק בגרסת ה-EXE.\n"
                          "אפשר לפתוח את דף הגרסאות ולהוריד ידנית.")
    update_open_page = "פתיחת דף הגרסאות"
    update_available_toast = "גרסה {v} זמינה — תפריט ← בדיקת עדכונים"
    s_auto_update = "בדיקת עדכונים אוטומטית בהפעלה"
    s_invert_page_drag = "היפוך כיוון הגרירה בין הלשוניות"
    update_banner = "יצאה גרסה חדשה: {v}   (מותקנת אצלכם {c})"
    update_banner_button = "הורדה והתקנה"
    update_banner_notes = "מה חדש"
    update_banner_dismiss = "לא עכשיו"
    update_ready = "הגרסה החדשה מוכנה — סוגר ופותח מחדש..."

    # -- main options menu (opened from the logo) ---------------------------
    menu_title = "אפשרויות"
    tip_options = "אפשרויות Musicolet"
    m_scan = "סריקת מדיה"
    m_full_scan = "סריקה מלאה מחדש"
    m_settings = "הגדרות"
    m_equalizer = "אקולייזר"
    m_sleep = "טיימר שינה"
    m_theme = "ערכת נושא"
    m_accent = "צבע הדגשה"
    m_backup = "גיבוי ושחזור"
    m_backup_save = "שמירת גיבוי..."
    m_backup_load = "שחזור מגיבוי..."
    m_help = "עזרה - מקש ימני"
    m_about = "אודות"
    m_exit = "יציאה"
    m_hide_tray = "הסתרה למגש המערכת"

    backup_filter = "גיבוי Musicolet (*.json)"
    backup_default_name = "musicolet-backup.json"
    backup_saved = "הגיבוי נשמר: {p} רשימות, {q} תורים, {s} שירים עם סטטיסטיקה"
    backup_restored = "שוחזר: {p} רשימות, {q} תורים, {b} סימניות"
    backup_missing = " ({n} קבצים לא נמצאו במאגר)"
    backup_failed = "השחזור נכשל"
    backup_confirm = ("שחזור מגיבוי יחליף את רשימות ההשמעה, התורים וההגדרות "
                      "הנוכחיים.\n\nלהמשיך?")

    # -- tapping the album art ----------------------------------------------
    art_tap_title = "לחיצה על התמונה"
    art_tap_question = ("מה תעשה לחיצה על תמונת האלבום?\n\n"
                        "אפשר לשנות את זה בכל רגע דרך הגדרות ← מראה.")
    art_tap_saved = "נשמר: לחיצה על התמונה = {name}"
    s_art_tap = "לחיצה על תמונת האלבום"
    art_tap_actions = {
        "ask": "לשאול בפעם הראשונה",
        "none": "כלום",
        "playpause": "נגן / השהה",
        "next": "השיר הבא",
        "previous": "השיר הקודם",
        "lyrics": "מעבר למילים",
        "queue": "מעבר לתור",
        "info": "פרטי השיר",
    }

    # -- extra sorting ------------------------------------------------------
    sort_name = "שם"
    sort_count = "מספר שירים"
    sort_total_time = "אורך כולל"

    # -- gestures help ------------------------------------------------------
    gestures_title = "מקש ימני = אצבע"
    gestures_help = (
        "המקש הימני מתנהג בדיוק כמו אצבע באנדרואיד:\n"
        "\n"
        "לחיצה ימנית קצרה = נגיעה — מנגן שיר, נכנס לאלבום\n"
        "לחיצה ימנית ארוכה = long-press — נפתח תפריט הפעולות\n"
        "גרירה ימנית למעלה/למטה = גלילה, עם המשך תנופה בשחרור\n"
        "גרירה ימנית הצידה על שורה = החלקה להסרה\n"
        "גרירה ימנית הצידה על רשימה = מעבר בין הלשוניות\n"
        "גרירה ימנית מידית הגרירה = הזזת שורה בתור\n"
        "\n"
        "המקש השמאלי נשאר ווינדוס רגיל: לחיצה בוחרת,\n"
        "לחיצה כפולה מפעילה, וגרירה מזיזה שורה בתור.\n"
        "\n"
        "לחיצה ארוכה על הבא/הקודם = הרצה קדימה/אחורה\n"
        "לחיצה ארוכה על נגן = עצירה"
    )

T = Strings()
