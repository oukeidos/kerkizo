from gi.repository import Gtk

CSS = b"""
.kerkizo { background: #0e1117; color: #e7ebf4; }
.kerkizo .panel { background: #181d26; border: 1px solid #313945; border-radius: 8px; padding: 8px; }
.kerkizo popover.subtitle-menu > contents { background: #181d26; border: 1px solid #384458; }
.kerkizo popover.subtitle-menu > arrow { background: #181d26; }
.kerkizo .video { background: #080b10; }
.kerkizo paned > separator { min-width: 10px; background: transparent; }
.kerkizo button, .kerkizo entry, .kerkizo searchentry {
    background: #272f3c; color: #e7ebf4; border: 1px solid transparent;
    border-radius: 7px; padding: 3px 8px; min-height: 21px; box-shadow: none; text-shadow: none;
}
.kerkizo.compact .panel { padding: 5px; }
.kerkizo.compact button, .kerkizo.compact entry, .kerkizo.compact searchentry {
    min-height: 20px; padding: 2px 7px;
}
.kerkizo button:hover { background: #384458; }
.kerkizo button:focus-visible, .kerkizo entry:focus-within { border-color: #76dcc1; }
.kerkizo button:disabled { opacity: 0.5; }
.kerkizo .tabs button { background: transparent; font-weight: bold; }
.kerkizo .tabs button.current { background: #1c403b; color: #83e9c6; }
.kerkizo .tabs button.current.notes { background: #2b3856; color: #cbd7ff; }
.kerkizo button.suggested-action { background: #71dfbc; color: #0a2420; font-weight: bold; }
.kerkizo .workbar button:not(.suggested-action) { background: transparent; }
.kerkizo .workbar button:hover { background: #303b4b; }
.kerkizo .workbar { padding-bottom: 2px; }
.kerkizo button.notes { color: #c6d4ff; }
.kerkizo textview, .kerkizo textview text, .kerkizo list, .kerkizo listview.long-cues { background: #10151e; color: #edf1fc; }
.kerkizo textview { border-radius: 6px; padding: 3px; font-size: 15px; }
.kerkizo textview:focus-within { outline: 1px solid #9fb4fc; }
.kerkizo .long-cues row, .kerkizo list row { padding: 4px 9px; border-bottom: 1px solid #242d39; }
.kerkizo .long-cues row:hover, .kerkizo list row:hover { background: #232d39; }
.kerkizo .long-cues row:selected, .kerkizo list row:selected { background: #20463f; color: #caffed; }
.kerkizo .long-cues box.playing, .kerkizo list row.playing { box-shadow: inset 3px 0 #ffb763; color: #ffd59e; }
.kerkizo .play-marker { opacity: 0; margin: 0 -5px; }
.kerkizo .playing .play-marker { opacity: 1; color: #ffb763; }
.kerkizo .long-cues check, .kerkizo list check { background: #1c2532; border-color: #728097; }
.kerkizo box.located { background: #27574e; border-radius: 4px; outline: 2px solid #79e6c4; color: #f3fff9; }
.kerkizo box.located .cue-time { color: #dcfff5; }
.kerkizo .playing .cue-time { color: #ffd59e; }
.kerkizo .muted { color: #acbbd1; font-size: 12px; }
.kerkizo scale highlight, .kerkizo scale slider { background: #70dbb9; }
.kerkizo .comment { margin-top: 0; border-top: 1px solid #313b4c; padding-top: 4px; }
.kerkizo .comment label { color: #c0d0ff; }
.kerkizo button.agent { color: #d4bdff; }
.kerkizo .tabs button.current.agent { background: #3b2e53; color: #eadfff; }
.kerkizo .agent-title { color: #d4b7ff; font-weight: bold; }
.kerkizo button.mail { background: transparent; border-bottom: 1px solid #313945; padding: 9px; }
.kerkizo button.mail:hover { background: #292c40; }
.kerkizo .focused-note { background: #233552; border-radius: 8px; }
.kerkizo .warning { color: #ffb763; }
.kerkizo entry selection, .kerkizo textview selection { background: #37675e; color: #ffffff; }
.kerkizo .cue-title { font-size: 20px; font-weight: bold; }
.kerkizo .cue-time { font-family: monospace; font-size: 12px; color: #b8cbe1; }
.kerkizo .cue-card { background: #111721; padding: 12px; border-radius: 9px; border: 1px solid #303947; }
.kerkizo .cue-accent { color: #7ce6c5; font-weight: bold; }
.kerkizo button.cue-active { color: #7ce6c5; background: #1c403b; border-color: #3b8272; }
.kerkizo button.cue-delete { color: #ffaaaa; background: transparent; }
.kerkizo button.cue-delete:hover { background: #503336; }
.kerkizo .cue-error { color: #ffaaaa; }
.kerkizo button.cue-danger { background: #af3c46; color: white; font-weight: bold; }
.kerkizo .long-cues check:checked, .kerkizo list check:checked { background: #71dfbc; color: #0a2420; border-color: #71dfbc; }
.kerkizo .card { padding: 12px; border: 1px solid #343a46; border-radius: 9px; }
.kerkizo .card.focused-note { border-color: #7daaf8; }
.kerkizo .note-text { font-size: 15px; font-weight: bold; margin: 3px 0; }
"""
_provider = None


def style(win):
    global _provider
    if _provider is None:
        _provider = Gtk.CssProvider()
        _provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(
            win.get_display(), _provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
    win.add_css_class("kerkizo")
