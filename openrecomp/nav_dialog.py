"""Confirmation dialog actions and view."""
from . import i18n
from .launcher_page import RELEASES_LATEST_URL

# Why the update helper did not install (its result.json "reason"; "" = an older helper that gave none)
UPDATE_FAILURE_TEXT = {"launcher_open": "@updates.why_launcher_open", "program_open": "@updates.why_program_open",
                       "verify": "@updates.why_verify", "files": "@updates.why_files"}


class Dialog:
    def _ask(self, kind):
        self._cancel_hold()
        self.overlay = "dialog"
        self.confirm_kind = kind
        self.exit_focus = 0

    def _start_checked(self, g, what, go):
        """Start through `go`, after the adapter's warning for this start (if it has one) was confirmed."""
        warning = getattr(g.a, "start_warning", None)
        text = warning(what) if callable(warning) else ""
        if not text:
            return go()
        self.start_warning = dict(text=text, go=go, adapter=g.a)
        self._ask("start_warning")

    def _dialog(self, a):
        if self.confirm_kind == "online_challenge":
            return self._online_challenge_dialog(a)
        if self.confirm_kind == "netext_forget":
            from . import nav_netext
            return nav_netext.dialog(self, a)
        if self.confirm_kind in ("update_progress", "setup_progress"):
            return self._progress_dialog(a)
        if self.confirm_kind.startswith("library_"):
            return self._library_dialog(a)
        if self.confirm_kind.startswith("setup_"):
            return self._setup_dialog(a)
        if self.confirm_kind == "update_restart":
            return self._update_restart_dialog(a)
        if self.confirm_kind == "update_failed":
            return self._update_failed_dialog(a)
        if self.confirm_kind == "tools_help":
            return self._tools_dialog(a)
        if self.confirm_kind == "uninstall_all":
            return self._uninstall_dialog(a)
        if a in ("left", "right", "up", "down"):
            self.exit_focus = 1 - self.exit_focus
        elif a == "back":
            self.overlay = None
        elif a == "confirm":
            yes = self.exit_focus == 1
            self.overlay = None
            if yes and self.confirm_kind == "exit":
                if not self._dry("@dry_quit"):
                    if self.request_quit():
                        self.overlay = None
                        self.on_quit()
            elif yes and self.confirm_kind == "cancel_build" and not self._dry("@dry_cancel_build"):
                if self._offline_action(self.game.a.build_cancel):
                    self.say("@cancelling_build")
            elif yes and self.confirm_kind == "stop_game" and not self._dry("@dry_stop"):
                self._offline_action(self.game.a.stop)
            elif yes and self.confirm_kind == "start_warning":
                warning = self.__dict__.pop("start_warning")
                confirmed = getattr(warning["adapter"], "start_warning_confirmed", None)
                if callable(confirmed):
                    confirmed(warning["text"])                     # the adapter does not ask again this session
                warning["go"]()                                    # the player read it and starts anyway
            elif yes and self.confirm_kind == "rebuild":
                self._start_build(self.game, force=True)
            elif yes and self.confirm_kind == "build_anyway":
                self.game.a.build_anyway()
                self._start_build(self.game)
            elif yes and self.confirm_kind == "t5_folder":
                # The one-time notice is told: remember it (the launcher's own config, nothing in the folder), then build.
                self.game.a.foreign_notice_done()
                if self.on_adapter_config:
                    self.on_adapter_config()
                self._start_build(self.game, force=bool(getattr(self, "build_force", False)))
            elif yes and self.confirm_kind == "controls_reset":
                self._reset_controls()
            elif yes and self.confirm_kind == "controls_replace_custom":
                g, value, step = self.ctl_setup_pending
                if g is self.game:
                    self._ctl_choose_setup(g, value, step, confirmed=True)
            elif yes and self.confirm_kind == "controls_fix_keyboard_overlap":
                self._ctl_write(self.game, "controls_fix_keyboard_overlap")
            elif yes and self.confirm_kind == "support_report":
                self._start_support(self.game, "report")
            elif yes and self.confirm_kind == "update":
                if self.update_state.get("phase") == "available" and self.update_state.get("version") == self.update_version:
                    if self.on_update_install and not self._dry("@updates.install"):
                        busy = self._launcher_update_busy()
                        if self.on_update_install() is not False:
                            self._ask("update_progress")     # step, MB, speed, time left -- and Cancel
                            if busy:
                                self.say("@updates.queued", 12)   # downloads now, installs when the game is closed

    # ---- the launcher's own update: progress (the dialog logic is shared: nav_progress)
    def _update_restart_dialog(self, a):
        """"Restart to finish": the launcher update is downloaded and checked. Later keeps it ready."""
        if a in ("left", "right", "up", "down"):
            self.exit_focus = 1 - self.exit_focus
        elif a == "back":
            self.overlay = None
            self.say("@updates.ready", 8)
        elif a == "confirm":
            self.overlay = None
            if self.exit_focus == 1 and self.on_update_apply is not None and self.on_update_apply():
                self.say("@updates.restarting", 12)
            else:
                self.say("@updates.ready", 8)

    def _view_update_restart(self, v):
        text = i18n.message("updates.restart_text", version=i18n.literal(str(self.update_state.get("version", ""))))
        if self.update_continues:
            text = i18n.message("updates.restart_text_game", text=text, game=i18n.literal(self.update_continues))
        v["dialog"] = dict(title="@updates.restart_title", text=text,
                           options=[dict(label="@updates.later", index=0, focused=self.exit_focus == 0),
                                    dict(label="@updates.restart_now", index=1, focused=self.exit_focus == 1)])
        v["hint"] = "@dialog_hint"
        v["prompts"] = [self.prompt("confirm", "@confirm"), self.prompt("right", "@switch"), self.prompt("back", "@updates.later")]

    # ---- the start after an update that was not installed (0.1.11): a dialog that stays, not a 12 s message
    def update_failed_ask(self, status, reason=""):
        """status "unchanged" (the helper gave up before it changed anything; reason = why) or "rolled_back"."""
        self.update_failure = dict(status=status, reason=reason)
        self._ask("update_failed")

    def _update_failed_dialog(self, a):
        """Buttons: 0 Try again (focused first), 1 Open download page, 2 Close."""
        if a in ("left", "right", "up", "down"):
            self.exit_focus = (self.exit_focus + (1 if a in ("right", "down") else 2)) % 3
        elif a == "back":
            self.overlay = None
        elif a == "confirm":
            choice = self.exit_focus
            self.overlay = None
            if choice == 0:
                self.update_retry = True
                phase = self.update_state.get("phase")
                if phase in ("idle", "checking") and self.on_update_check and not self._dry("@updates.check"):
                    self.on_update_check()        # also makes a pending or running automatic check answer aloud
                    if phase == "idle":
                        self.say("@updates.checking")
                        return
                self._check_update()
            elif choice == 1 and not self._dry("@updates.download_page"):
                self.pending_url = RELEASES_LATEST_URL
                self.say("@updates.opening_page")

    def _view_update_failed(self, v):
        failure = self.update_failure
        if failure.get("status") == "rolled_back":
            # the files could not be exchanged (one in use, no rights), or the new version did not start
            why = "@updates.why_files" if failure.get("reason") == "files" else "@updates.why_rolled_back"
        else:
            why = UPDATE_FAILURE_TEXT.get(failure.get("reason"), "@updates.why_other")
        labels = ("@updates.try_again", "@updates.download_page", "@close")
        v["dialog"] = dict(updateFailed=True, title="@updates.failed_title", text=i18n.message("updates.failed_text", why=why),
                           options=[dict(label=label, index=index, focused=self.exit_focus == index)
                                    for index, label in enumerate(labels)])
        v["hint"] = "@updates.failed_hint"
        v["prompts"] = [self.prompt("confirm", "@confirm"), self.prompt("right", "@switch"), self.prompt("back", "@close")]

    def _view_update_progress(self, v):
        from .nav_progress import cancel_safe
        st = self.update_state
        progress = "@setup.installing_wait" if not cancel_safe(st) and not st.get("cancelling") else self._update_progress_line()
        text = i18n.message("updates.progress_text", version=i18n.literal(str(st.get("version", ""))), progress=progress)
        self._view_progress_dialog(v, "@updates.progress_title", text, st)

    # ---- complete uninstall (0.1.3): the list first, then Cancel / keep saves / remove everything
    def uninstall_ask(self):
        on_uninstall = getattr(self, "on_uninstall", None)
        if on_uninstall is None or self._dry("@uninstall.title"):
            return
        self.uninstall_plan = on_uninstall("plan", None) or {}
        self._ask("uninstall_all")

    def _uninstall_dialog(self, a):
        if a in ("left", "right", "up", "down"):
            self.exit_focus = (self.exit_focus + (1 if a in ("right", "down") else 2)) % 3
        elif a == "back":
            self.overlay = None
        elif a == "confirm":
            choice = self.exit_focus
            self.overlay = None
            if choice in (1, 2):
                self.on_uninstall("run", choice == 1)        # keep saves and replays = option 1

    def _view_uninstall_dialog(self, v):
        plan = getattr(self, "uninstall_plan", None) or {}
        lines = [i18n.message("uninstall.line_game", folder=i18n.literal(g["root"])) for g in plan.get("games", [])]
        lines += [i18n.message("uninstall.line_skipped", folder=i18n.literal(s["root"])) for s in plan.get("skipped", [])]
        if plan.get("data"):
            lines.append(i18n.message("uninstall.line_data", folder=i18n.literal(plan["data"])))
        if plan.get("program"):
            lines.append(i18n.message("uninstall.line_program", folder=i18n.literal(plan["program"])))
        text = i18n.message("uninstall.text_list", count=len(lines))
        for line in lines:
            text = i18n.message("uninstall.join", text=text, line=line)
        v["dialog"] = dict(title="@uninstall.title", text=text,
                           options=[dict(label=label, index=index, focused=self.exit_focus == index)
                                    for index, label in enumerate(("@cancel", "@uninstall.keep_saves", "@uninstall.everything"))])
        v["hint"] = "@dialog_hint"
        v["prompts"] = [self.prompt("confirm", "@confirm"), self.prompt("right", "@switch"), self.prompt("back", "@cancel")]

    def _view_dialog(self, v):
        if self.confirm_kind == "online_challenge":
            return self._view_online_challenge(v)
        if self.confirm_kind == "netext_forget":
            from . import nav_netext
            return nav_netext.view_dialog(self, v)
        if self.confirm_kind == "update_progress":
            return self._view_update_progress(v)
        if self.confirm_kind == "setup_progress":
            return self._view_setup_progress(v)
        if self.confirm_kind.startswith("library_"):
            return self._view_library_dialog(v)
        if self.confirm_kind.startswith("setup_"):
            return self._view_setup_dialog(v)
        if self.confirm_kind == "update_restart":
            return self._view_update_restart(v)
        if self.confirm_kind == "update_failed":
            return self._view_update_failed(v)
        if self.confirm_kind == "tools_help":
            return self._view_tools_dialog(v)
        if self.confirm_kind == "uninstall_all":
            return self._view_uninstall_dialog(v)
        if self.confirm_kind == "exit":
            title, text = "@dialog.quit.title", "@dialog.quit.text"
        elif self.confirm_kind == "stop_game":
            title, text = "@dialog.stop.title", "@dialog.stop.text"
        elif self.confirm_kind == "start_warning":
            title, text = "@dialog.start_warning.title", self.start_warning["text"]
        elif self.confirm_kind == "rebuild":
            title, text = "@dialog.rebuild.title", "@dialog.rebuild.text"
        elif self.confirm_kind == "build_anyway":
            title, text = "@dialog.build_anyway.title", "@dialog.build_anyway.text"
        elif self.confirm_kind == "t5_folder":
            title, text = "@dialog.t5_folder.title", "@dialog.t5_folder.text"
        elif self.confirm_kind == "controls_reset":
            title, text = "@controls.reset", "@controls.reset_confirm"
        elif self.confirm_kind == "controls_replace_custom":
            title, text = "@controls.local.title", "@controls.local.replace_custom"
        elif self.confirm_kind == "controls_fix_keyboard_overlap":
            title, text = "@controls.reset", "@controls.local.reset_overlap"
        elif self.confirm_kind == "support_report":
            title, text = "@support.report.confirm.title", "@support.report.confirm.text"
            text = self.game.a.support_state().get("confirm_text", text)
        elif self.confirm_kind == "update":
            title = "@updates.confirm.title"
            text = i18n.message("updates.confirm.text", version=self.update_version,
                                size=max(1, round(int(self.update_state.get("size") or 0) / 1_000_000)),
                                notes=i18n.literal(" ".join(str(self.update_state.get("notes", "")).split())[:300]))
        else:
            title, text = "@dialog.cancel.title", "@dialog.cancel.text"
        v["dialog"] = dict(title=title, text=text, options=[dict(label="@no", index=0, focused=self.exit_focus == 0), dict(label="@yes", index=1, focused=self.exit_focus == 1)])
        if self.confirm_kind == "update":
            v["dialog"]["options"][1]["label"] = "@updates.install"
        v["hint"] = "@dialog_hint"
        v["prompts"] = [self.prompt("confirm", "@confirm"), self.prompt("right", "@switch"), self.prompt("back", "@cancel")]
