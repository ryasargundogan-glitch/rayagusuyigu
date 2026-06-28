import json
import os
import uuid
import threading
import time
from datetime import datetime, date, timedelta
import customtkinter as ctk
from tkinter import messagebox, StringVar
from tkcalendar import DateEntry
import tkinter as tk
from tkinter import ttk
from plyer import notification as plyer_notify
try:
    import requests as _requests
    HAS_REQUESTS = True
except ImportError:
    HAS_REQUESTS = False

DATA_FILE   = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")


def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"server_url": ""}   # boşsa yerel mod


def save_config(cfg):
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


CONFIG = load_config()

PRIORITY_COLORS = {
    "Düşük":  "#4CAF50",
    "Orta":   "#FF9800",
    "Yüksek": "#F44336",
}

STATUS_LIST    = ["Bekliyor", "Devam Ediyor", "Tamamlandı"]
PRIORITY_LIST  = ["Düşük", "Orta", "Yüksek"]
RECUR_LIST     = ["Yok", "Günlük", "Haftalık", "Aylık"]


# ─────────────────────────────────────────────
#  Persistence  (yerel veya bulut)
# ─────────────────────────────────────────────
def _server() -> str:
    return CONFIG.get("server_url", "").rstrip("/")


def _is_cloud() -> bool:
    return bool(_server()) and HAS_REQUESTS


def load_data():
    if _is_cloud():
        try:
            import requests
            t = requests.get(_server() + "/api/tasks",  timeout=6).json()
            n = requests.get(_server() + "/api/notes",  timeout=6).json()
            d = {"tasks": t, "notes": n, "notified": []}
            # merge notified list from local cache
            local = _load_local()
            d["notified"] = local.get("notified", [])
            return d
        except Exception as e:
            messagebox.showwarning("Bulut Bağlantısı",
                                   f"Sunucuya ulaşılamadı, yerel veriler kullanılıyor.\n{e}")
    return _load_local()


def _load_local():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
            d.setdefault("tasks", [])
            d.setdefault("notes", [])
            d.setdefault("notified", [])
            return d
    return {"tasks": [], "notes": [], "notified": []}


def save_data(data):
    # her zaman yerel kaydet (offline destek + notified cache)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


# ─────────────────────────────────────────────
#  Recurrence helper
# ─────────────────────────────────────────────
def next_due(due_str: str, recurrence: str) -> str:
    d = datetime.strptime(due_str, "%d.%m.%Y").date()
    if recurrence == "Günlük":
        d += timedelta(days=1)
    elif recurrence == "Haftalık":
        d += timedelta(weeks=1)
    elif recurrence == "Aylık":
        # same day next month
        month = d.month + 1
        year  = d.year + (month - 1) // 12
        month = (month - 1) % 12 + 1
        import calendar
        day = min(d.day, calendar.monthrange(year, month)[1])
        d = d.replace(year=year, month=month, day=day)
    return d.strftime("%d.%m.%Y")


def spawn_recurrence(task: dict) -> dict:
    """Return a new task that is the next occurrence of a recurring task."""
    new = dict(task)
    new["id"]      = str(uuid.uuid4())
    new["status"]  = "Bekliyor"
    new["due"]     = next_due(task["due"], task["recurrence"])
    new["created"] = datetime.now().strftime("%d.%m.%Y %H:%M")
    return new


# ─────────────────────────────────────────────
#  Notification thread
# ─────────────────────────────────────────────
class NotifierThread(threading.Thread):
    def __init__(self, data_ref, save_fn):
        super().__init__(daemon=True)
        self.data    = data_ref
        self.save_fn = save_fn

    def run(self):
        while True:
            self._check()
            time.sleep(60)

    def _check(self):
        today     = date.today()
        today_str = today.strftime("%Y-%m-%d")
        changed   = False

        for t in self.data["tasks"]:
            if t.get("status") == "Tamamlandı":
                continue
            due_str = t.get("due", "")
            if not due_str:
                continue
            try:
                due = datetime.strptime(due_str, "%d.%m.%Y").date()
            except ValueError:
                continue

            diff = (due - today).days
            if diff > 1:
                continue   # more than 1 day away – skip

            key = f"{t['id']}_{today_str}"
            if key in self.data["notified"]:
                continue

            if diff < 0:
                msg = f"'{t['title']}' görevi {abs(diff)} gün gecikmiş!"
            elif diff == 0:
                msg = f"'{t['title']}' görevi bugün teslim!"
            else:
                msg = f"'{t['title']}' görevi yarın teslim."

            try:
                plyer_notify.notify(
                    title="Görev Planlayıcı – Hatırlatıcı",
                    message=msg,
                    app_name="Görev Planlayıcı",
                    timeout=8,
                )
            except Exception:
                pass

            self.data["notified"].append(key)
            # keep list tidy (max 500 entries)
            if len(self.data["notified"]) > 500:
                self.data["notified"] = self.data["notified"][-500:]
            changed = True

        if changed:
            self.save_fn()


# ─────────────────────────────────────────────
#  Task Dialog
# ─────────────────────────────────────────────
class TaskDialog(ctk.CTkToplevel):
    def __init__(self, master, task=None):
        super().__init__(master)
        self.result = None
        self.title("Görev Düzenle" if task else "Yeni Görev")
        self.geometry("440x530")
        self.resizable(False, False)
        self.grab_set()

        pad = {"padx": 16, "pady": 5}

        ctk.CTkLabel(self, text="Başlık *", anchor="w").pack(fill="x", **pad)
        self.title_entry = ctk.CTkEntry(self, placeholder_text="Görev başlığı...")
        self.title_entry.pack(fill="x", **pad)

        ctk.CTkLabel(self, text="Açıklama", anchor="w").pack(fill="x", **pad)
        self.desc_box = ctk.CTkTextbox(self, height=65)
        self.desc_box.pack(fill="x", **pad)

        row = ctk.CTkFrame(self, fg_color="transparent")
        row.pack(fill="x", **pad)

        left = ctk.CTkFrame(row, fg_color="transparent")
        left.pack(side="left", expand=True, fill="x", padx=(0, 6))
        ctk.CTkLabel(left, text="Öncelik", anchor="w").pack(fill="x")
        self.priority_var = StringVar(value="Orta")
        ctk.CTkOptionMenu(left, variable=self.priority_var,
                          values=PRIORITY_LIST).pack(fill="x")

        mid = ctk.CTkFrame(row, fg_color="transparent")
        mid.pack(side="left", expand=True, fill="x", padx=(0, 6))
        ctk.CTkLabel(mid, text="Durum", anchor="w").pack(fill="x")
        self.status_var = StringVar(value="Bekliyor")
        ctk.CTkOptionMenu(mid, variable=self.status_var,
                          values=STATUS_LIST).pack(fill="x")

        right = ctk.CTkFrame(row, fg_color="transparent")
        right.pack(side="left", expand=True, fill="x")
        ctk.CTkLabel(right, text="Tekrar", anchor="w").pack(fill="x")
        self.recur_var = StringVar(value="Yok")
        ctk.CTkOptionMenu(right, variable=self.recur_var,
                          values=RECUR_LIST).pack(fill="x")

        ctk.CTkLabel(self, text="Kategori", anchor="w").pack(fill="x", **pad)
        self.cat_entry = ctk.CTkEntry(self, placeholder_text="örn. İş, Kişisel...")
        self.cat_entry.pack(fill="x", **pad)

        ctk.CTkLabel(self, text="Son Tarih", anchor="w").pack(fill="x", **pad)
        self.date_entry = DateEntry(self, date_pattern="dd.mm.yyyy",
                                    background="#1f6aa5", foreground="white",
                                    borderwidth=0, font=("Segoe UI", 11))
        self.date_entry.pack(fill="x", padx=16, pady=5, ipady=4)

        # notification reminder
        notif_row = ctk.CTkFrame(self, fg_color="transparent")
        notif_row.pack(fill="x", **pad)
        self.notif_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(notif_row, text="Son tarihe 1 gün kala bildirim gönder",
                        variable=self.notif_var).pack(side="left")

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=16, pady=14)
        ctk.CTkButton(btn_row, text="İptal", fg_color="gray40",
                      command=self.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btn_row, text="Kaydet",
                      command=self._save).pack(side="right")

        if task:
            self.title_entry.insert(0, task.get("title", ""))
            self.desc_box.insert("1.0", task.get("desc", ""))
            self.priority_var.set(task.get("priority", "Orta"))
            self.status_var.set(task.get("status", "Bekliyor"))
            self.recur_var.set(task.get("recurrence", "Yok"))
            self.cat_entry.insert(0, task.get("category", ""))
            self.notif_var.set(task.get("notify", True))
            if task.get("due"):
                try:
                    self.date_entry.set_date(
                        datetime.strptime(task["due"], "%d.%m.%Y"))
                except Exception:
                    pass

        self.title_entry.focus()

    def _save(self):
        title = self.title_entry.get().strip()
        if not title:
            messagebox.showwarning("Uyarı", "Başlık boş bırakılamaz.", parent=self)
            return
        self.result = {
            "id":         str(uuid.uuid4()),
            "title":      title,
            "desc":       self.desc_box.get("1.0", "end").strip(),
            "priority":   self.priority_var.get(),
            "status":     self.status_var.get(),
            "recurrence": self.recur_var.get(),
            "category":   self.cat_entry.get().strip(),
            "due":        self.date_entry.get_date().strftime("%d.%m.%Y"),
            "notify":     self.notif_var.get(),
            "created":    datetime.now().strftime("%d.%m.%Y %H:%M"),
        }
        self.destroy()


# ─────────────────────────────────────────────
#  Drag-and-drop Treeview mixin
# ─────────────────────────────────────────────
class DnDTreeview(ttk.Treeview):
    """Treeview with drag-and-drop row reordering."""

    def __init__(self, *args, on_reorder=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._on_reorder = on_reorder
        self._drag_item  = None
        self._indicator  = None   # visual line

        self.bind("<ButtonPress-1>",   self._drag_start)
        self.bind("<B1-Motion>",       self._drag_motion)
        self.bind("<ButtonRelease-1>", self._drag_end)

    # ── internal helpers ─────────────────────
    def _drag_start(self, event):
        item = self.identify_row(event.y)
        col  = self.identify_column(event.x)
        # only drag on the row body, not headings
        if item and self.identify("region", event.x, event.y) == "cell":
            self._drag_item = item
            self.selection_set(item)
        else:
            self._drag_item = None

    def _drag_motion(self, event):
        if not self._drag_item:
            return
        target = self.identify_row(event.y)
        self._draw_indicator(target)

    def _drag_end(self, event):
        if not self._drag_item:
            return
        self._clear_indicator()
        target = self.identify_row(event.y)
        if target and target != self._drag_item:
            self._move_item(self._drag_item, target, event.y)
        self._drag_item = None

    def _draw_indicator(self, target):
        self._clear_indicator()
        if not target:
            return
        bbox = self.bbox(target)
        if not bbox:
            return
        x, y, w, h = bbox
        # draw a line above or below depending on position
        line_y = y + h // 2
        self._indicator = self.create_line(
            x, line_y, x + w, line_y,
            fill="#1f6aa5", width=2, tags="_dnd_indicator"
        ) if hasattr(self, "create_line") else None

    def _clear_indicator(self):
        try:
            self.delete("_dnd_indicator")
        except Exception:
            pass

    def _move_item(self, src, dst, mouse_y):
        children = list(self.get_children())
        si = children.index(src)
        di = children.index(dst)
        if si == di:
            return

        # insert above or below dst based on mouse position
        dst_bbox = self.bbox(dst)
        if dst_bbox:
            _, dy, _, dh = dst_bbox
            if mouse_y > dy + dh // 2:
                di = di + 1 if di > si else di

        children.pop(si)
        children.insert(di if di <= si else di - 1, src)

        # re-insert all rows in new order
        for idx, item in enumerate(children):
            self.move(item, "", idx)

        if self._on_reorder:
            self._on_reorder([self.item(i, "values")[0] for i in children])


# ─────────────────────────────────────────────
#  Tasks Tab
# ─────────────────────────────────────────────
class TasksTab(ctk.CTkFrame):
    def __init__(self, master, data, on_change):
        super().__init__(master, fg_color="transparent")
        self.data      = data
        self.on_change = on_change
        self._build()
        self.refresh()

    def _build(self):
        # toolbar
        toolbar = ctk.CTkFrame(self, fg_color="transparent")
        toolbar.pack(fill="x", padx=16, pady=(12, 4))

        ctk.CTkButton(toolbar, text="+ Yeni Görev", width=130,
                      command=self._add).pack(side="left")
        ctk.CTkButton(toolbar, text="Düzenle", width=100, fg_color="gray40",
                      command=self._edit).pack(side="left", padx=6)
        ctk.CTkButton(toolbar, text="Sil", width=80, fg_color="#c0392b",
                      command=self._delete).pack(side="left")

        drag_hint = ctk.CTkLabel(toolbar,
                                  text="  ↕ Satırları sürükleyerek sıralayabilirsiniz",
                                  text_color="gray60", font=("Segoe UI", 10))
        drag_hint.pack(side="left", padx=12)

        # filters
        flt = ctk.CTkFrame(self, fg_color="transparent")
        flt.pack(fill="x", padx=16, pady=4)

        ctk.CTkLabel(flt, text="Durum:").pack(side="left")
        self.flt_status = StringVar(value="Tümü")
        ctk.CTkOptionMenu(flt, variable=self.flt_status,
                          values=["Tümü"] + STATUS_LIST,
                          width=150,
                          command=lambda _: self.refresh()).pack(side="left", padx=6)

        ctk.CTkLabel(flt, text="Öncelik:").pack(side="left", padx=(12, 0))
        self.flt_pri = StringVar(value="Tümü")
        ctk.CTkOptionMenu(flt, variable=self.flt_pri,
                          values=["Tümü"] + PRIORITY_LIST,
                          width=130,
                          command=lambda _: self.refresh()).pack(side="left", padx=6)

        self.search_var = StringVar()
        self.search_var.trace_add("write", lambda *_: self.refresh())
        ctk.CTkEntry(flt, textvariable=self.search_var,
                     placeholder_text="Ara...", width=180).pack(side="right")

        # treeview
        cols = ("title", "category", "priority", "status", "recurrence", "due")
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Custom.Treeview",
                        background="#2b2b2b", foreground="white",
                        fieldbackground="#2b2b2b", rowheight=28,
                        font=("Segoe UI", 10))
        style.configure("Custom.Treeview.Heading",
                        background="#1a1a2e", foreground="white",
                        font=("Segoe UI", 10, "bold"))
        style.map("Custom.Treeview",
                  background=[("selected", "#1f6aa5")],
                  foreground=[("selected", "white")])

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=16, pady=(4, 4))

        self.tree = DnDTreeview(frame, columns=cols, show="headings",
                                style="Custom.Treeview",
                                on_reorder=self._reorder)

        headers = {
            "title":      ("Başlık",    240),
            "category":   ("Kategori",  100),
            "priority":   ("Öncelik",    80),
            "status":     ("Durum",     115),
            "recurrence": ("Tekrar",     80),
            "due":        ("Son Tarih",  95),
        }
        for col, (hdr, w) in headers.items():
            self.tree.heading(col, text=hdr)
            self.tree.column(col, width=w, minwidth=50)

        vsb = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        vsb.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<Double-1>",        lambda _: self._edit())
        self.tree.bind("<Delete>",          lambda _: self._delete())
        self.tree.bind("<<TreeviewSelect>>", self._show_detail)

        # detail panel
        self.detail = ctk.CTkFrame(self, height=90)
        self.detail.pack(fill="x", padx=16, pady=(0, 16))
        self.detail_label = ctk.CTkLabel(self.detail, text="",
                                         anchor="w", justify="left",
                                         wraplength=850)
        self.detail_label.pack(padx=12, pady=8, fill="x")

        self._sort_col = None
        self._sort_rev = False

    # ── filter/display ───────────────────────
    def _visible_tasks(self):
        s = self.flt_status.get()
        p = self.flt_pri.get()
        q = self.search_var.get().lower()
        return [
            t for t in self.data["tasks"]
            if (s == "Tümü" or t.get("status") == s)
            and (p == "Tümü" or t.get("priority") == p)
            and (not q or q in t.get("title", "").lower()
                       or q in t.get("category", "").lower())
        ]

    def refresh(self):
        for row in self.tree.get_children():
            self.tree.delete(row)
        tasks = self._visible_tasks()
        if self._sort_col:
            tasks = sorted(tasks,
                           key=lambda t: t.get(self._sort_col, ""),
                           reverse=self._sort_rev)
        for t in tasks:
            self.tree.insert("", "end", iid=t["id"],
                             values=(t["title"],
                                     t.get("category", ""),
                                     t["priority"],
                                     t["status"],
                                     t.get("recurrence", "Yok"),
                                     t.get("due", "")),
                             tags=(t["priority"],))
        for pri, color in PRIORITY_COLORS.items():
            self.tree.tag_configure(pri, foreground=color)
        self.detail_label.configure(text="")

    def _reorder(self, ordered_titles):
        """Called by DnDTreeview after a drag-drop reorder."""
        # build a title→task map (use first match – titles may not be unique)
        title_to_task = {}
        for t in self.data["tasks"]:
            title_to_task.setdefault(t["title"], t)

        # reorder data["tasks"] to match the new visual order;
        # tasks not currently visible stay at the end
        visible_ids = {t["id"] for t in self._visible_tasks()}
        new_order   = []
        used        = set()

        # add visible tasks in drag-drop order
        visible_by_id = {t["id"]: t for t in self.data["tasks"]}
        visible_iids  = list(self.tree.get_children())  # current order in tree
        for iid in visible_iids:
            t = visible_by_id.get(iid)
            if t:
                new_order.append(t)
                used.add(t["id"])

        # append hidden tasks
        for t in self.data["tasks"]:
            if t["id"] not in used:
                new_order.append(t)

        self.data["tasks"] = new_order
        self.on_change()

    # ── CRUD ─────────────────────────────────
    def _selected_task(self):
        sel = self.tree.selection()
        if not sel:
            return None
        return next((t for t in self.data["tasks"] if t["id"] == sel[0]), None)

    def _show_detail(self, _=None):
        t = self._selected_task()
        if not t:
            return
        recur = t.get("recurrence", "Yok")
        recur_str = f"  |  Tekrar: {recur}" if recur != "Yok" else ""
        desc  = t.get("desc") or "—"
        text  = (f"[{t['priority']}]  {t['title']}   |   "
                 f"Durum: {t['status']}   |   Son Tarih: {t.get('due','—')}   |   "
                 f"Kategori: {t.get('category','—')}{recur_str}\n{desc}")
        self.detail_label.configure(text=text)

    def _add(self):
        dlg = TaskDialog(self)
        self.wait_window(dlg)
        if dlg.result:
            self.data["tasks"].append(dlg.result)
            self.on_change()
            self.refresh()

    def _edit(self):
        task = self._selected_task()
        if not task:
            messagebox.showinfo("Bilgi", "Lütfen bir görev seçin.")
            return
        old_status = task.get("status")
        dlg = TaskDialog(self, task)
        self.wait_window(dlg)
        if dlg.result:
            dlg.result["id"]      = task["id"]
            dlg.result["created"] = task.get("created", "")
            idx = next(i for i, t in enumerate(self.data["tasks"])
                       if t["id"] == task["id"])
            self.data["tasks"][idx] = dlg.result

            # handle recurrence: if just marked done, spawn next occurrence
            new_status  = dlg.result.get("status")
            recurrence  = dlg.result.get("recurrence", "Yok")
            if (old_status != "Tamamlandı"
                    and new_status == "Tamamlandı"
                    and recurrence != "Yok"):
                next_task = spawn_recurrence(dlg.result)
                self.data["tasks"].insert(idx + 1, next_task)
                messagebox.showinfo(
                    "Tekrar Görevi",
                    f"Görev tamamlandı.\nSonraki tekrar oluşturuldu: {next_task['due']}"
                )

            self.on_change()
            self.refresh()

    def _delete(self):
        task = self._selected_task()
        if not task:
            return
        if messagebox.askyesno("Sil", f"'{task['title']}' silinsin mi?"):
            self.data["tasks"] = [t for t in self.data["tasks"]
                                  if t["id"] != task["id"]]
            self.on_change()
            self.refresh()


# ─────────────────────────────────────────────
#  Notes Tab
# ─────────────────────────────────────────────
class NotesTab(ctk.CTkFrame):
    def __init__(self, master, data, on_change):
        super().__init__(master, fg_color="transparent")
        self.data = data
        self.on_change = on_change
        self._current_id = None
        self._build()
        self.refresh_list()

    def _build(self):
        paned = tk.PanedWindow(self, orient="horizontal",
                               sashwidth=4, bg="#2b2b2b")
        paned.pack(fill="both", expand=True, padx=16, pady=16)

        left = ctk.CTkFrame(paned, width=220)
        paned.add(left, minsize=160)

        btn_row = ctk.CTkFrame(left, fg_color="transparent")
        btn_row.pack(fill="x", padx=8, pady=8)
        ctk.CTkButton(btn_row, text="+ Not", width=80,
                      command=self._new_note).pack(side="left")
        ctk.CTkButton(btn_row, text="Sil", width=60, fg_color="#c0392b",
                      command=self._delete_note).pack(side="left", padx=4)

        self.note_list = tk.Listbox(left, bg="#1a1a2e", fg="white",
                                    selectbackground="#1f6aa5",
                                    activestyle="none", relief="flat",
                                    font=("Segoe UI", 10), bd=0,
                                    highlightthickness=0)
        self.note_list.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        self.note_list.bind("<<ListboxSelect>>", self._load_note)

        right = ctk.CTkFrame(paned)
        paned.add(right, minsize=300)

        title_row = ctk.CTkFrame(right, fg_color="transparent")
        title_row.pack(fill="x", padx=12, pady=(10, 4))
        ctk.CTkLabel(title_row, text="Başlık:").pack(side="left")
        self.note_title = ctk.CTkEntry(title_row, placeholder_text="Not başlığı...")
        self.note_title.pack(side="left", fill="x", expand=True, padx=8)

        self.note_body = ctk.CTkTextbox(right, font=("Segoe UI", 11))
        self.note_body.pack(fill="both", expand=True, padx=12, pady=(0, 4))

        save_row = ctk.CTkFrame(right, fg_color="transparent")
        save_row.pack(fill="x", padx=12, pady=(0, 10))
        self.save_info = ctk.CTkLabel(save_row, text="", text_color="gray60",
                                      font=("Segoe UI", 9))
        self.save_info.pack(side="left")
        ctk.CTkButton(save_row, text="Kaydet  (Ctrl+S)", width=160,
                      command=self._save_note).pack(side="right")

        self.note_body.bind("<Control-s>", lambda _: self._save_note())
        self.note_title.bind("<Control-s>", lambda _: self._save_note())

    def refresh_list(self):
        self.note_list.delete(0, "end")
        for n in self.data["notes"]:
            self.note_list.insert("end", n["title"] or "Başlıksız")

    def _new_note(self):
        note = {
            "id":      str(uuid.uuid4()),
            "title":   "Yeni Not",
            "body":    "",
            "updated": datetime.now().strftime("%d.%m.%Y %H:%M"),
        }
        self.data["notes"].insert(0, note)
        self.on_change()
        self.refresh_list()
        self.note_list.selection_set(0)
        self._load_note()

    def _load_note(self, _=None):
        sel = self.note_list.curselection()
        if not sel:
            return
        note = self.data["notes"][sel[0]]
        self._current_id = note["id"]
        self.note_title.delete(0, "end")
        self.note_title.insert(0, note["title"])
        self.note_body.delete("1.0", "end")
        self.note_body.insert("1.0", note["body"])
        self.save_info.configure(text=f"Son güncelleme: {note.get('updated','')}")

    def _save_note(self):
        if self._current_id is None:
            return
        idx = next((i for i, n in enumerate(self.data["notes"])
                    if n["id"] == self._current_id), None)
        if idx is None:
            return
        self.data["notes"][idx]["title"]   = self.note_title.get().strip() or "Başlıksız"
        self.data["notes"][idx]["body"]    = self.note_body.get("1.0", "end").rstrip()
        self.data["notes"][idx]["updated"] = datetime.now().strftime("%d.%m.%Y %H:%M")
        self.on_change()
        self.refresh_list()
        self.note_list.selection_set(idx)
        self.save_info.configure(
            text=f"Son güncelleme: {self.data['notes'][idx]['updated']}")

    def _delete_note(self):
        sel = self.note_list.curselection()
        if not sel:
            return
        note = self.data["notes"][sel[0]]
        if messagebox.askyesno("Sil", f"'{note['title']}' silinsin mi?"):
            self.data["notes"].pop(sel[0])
            self._current_id = None
            self.on_change()
            self.refresh_list()
            self.note_title.delete(0, "end")
            self.note_body.delete("1.0", "end")
            self.save_info.configure(text="")


# ─────────────────────────────────────────────
#  Dashboard Tab
# ─────────────────────────────────────────────
class DashboardTab(ctk.CTkFrame):
    def __init__(self, master, data):
        super().__init__(master, fg_color="transparent")
        self.data = data
        self._build()

    def _build(self):
        ctk.CTkLabel(self, text="Özet", font=("Segoe UI", 18, "bold")
                     ).pack(pady=(20, 12))
        self.cards_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.cards_frame.pack(fill="x", padx=24)
        self.upcoming_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.upcoming_frame.pack(fill="both", expand=True, padx=24)
        self.refresh()

    def _card(self, parent, title, value, color):
        card = ctk.CTkFrame(parent, fg_color=color, corner_radius=12,
                            width=155, height=100)
        card.pack_propagate(False)
        card.pack(side="left", padx=8, pady=10)
        ctk.CTkLabel(card, text=str(value), font=("Segoe UI", 32, "bold"),
                     text_color="white").pack(pady=(16, 0))
        ctk.CTkLabel(card, text=title, font=("Segoe UI", 10),
                     text_color="white").pack()

    def refresh(self):
        for w in self.cards_frame.winfo_children():
            w.destroy()
        for w in self.upcoming_frame.winfo_children():
            w.destroy()

        tasks    = self.data["tasks"]
        total    = len(tasks)
        done     = sum(1 for t in tasks if t["status"] == "Tamamlandı")
        ongoing  = sum(1 for t in tasks if t["status"] == "Devam Ediyor")
        waiting  = sum(1 for t in tasks if t["status"] == "Bekliyor")
        high     = sum(1 for t in tasks if t["priority"] == "Yüksek"
                       and t["status"] != "Tamamlandı")
        notes_ct = len(self.data["notes"])

        self._card(self.cards_frame, "Toplam Görev",   total,    "#1f6aa5")
        self._card(self.cards_frame, "Tamamlandı",     done,     "#27ae60")
        self._card(self.cards_frame, "Devam Ediyor",   ongoing,  "#f39c12")
        self._card(self.cards_frame, "Bekliyor",       waiting,  "#7f8c8d")
        self._card(self.cards_frame, "Yüksek Öncelik", high,     "#c0392b")
        self._card(self.cards_frame, "Notlar",         notes_ct, "#8e44ad")

        today    = datetime.now().date()
        upcoming = []
        for t in tasks:
            if t["status"] == "Tamamlandı":
                continue
            try:
                d    = datetime.strptime(t["due"], "%d.%m.%Y").date()
                diff = (d - today).days
                if diff <= 7:
                    upcoming.append((diff, t))
            except Exception:
                pass
        upcoming.sort(key=lambda x: x[0])

        if upcoming:
            ctk.CTkLabel(self.upcoming_frame,
                         text="Yaklaşan Görevler (7 gün)",
                         font=("Segoe UI", 13, "bold")
                         ).pack(anchor="w", pady=(12, 4))
            for diff, t in upcoming[:10]:
                color = ("#c0392b" if diff < 0
                         else "#f39c12" if diff <= 2
                         else "#ecf0f1")
                label = ("Gecikmiş!" if diff < 0
                         else "Bugün" if diff == 0
                         else f"{diff} gün sonra")
                recur = t.get("recurrence", "Yok")
                recur_str = f"  🔁 {recur}" if recur != "Yok" else ""
                row_text = (f"  {t['title']}   [{t['priority']}]   "
                            f"{t.get('due','')}  —  {label}{recur_str}")
                ctk.CTkLabel(self.upcoming_frame, text=row_text, anchor="w",
                             text_color=color, font=("Segoe UI", 10)
                             ).pack(fill="x", padx=16)


# ─────────────────────────────────────────────
#  Main App
# ─────────────────────────────────────────────
# ─────────────────────────────────────────────
#  Settings Dialog
# ─────────────────────────────────────────────
class SettingsDialog(ctk.CTkToplevel):
    def __init__(self, master):
        super().__init__(master)
        self.title("Ayarlar — Bulut Senkronizasyon")
        self.geometry("480x260")
        self.resizable(False, False)
        self.grab_set()

        pad = {"padx": 20, "pady": 8}

        ctk.CTkLabel(self, text="Bulut Sunucu URL'si", anchor="w",
                     font=("Segoe UI", 13, "bold")).pack(fill="x", **pad)

        info = ("Railway'e deploy ettikten sonra aldığınız URL'yi buraya girin.\n"
                "Örnek: https://gorev-planlayici.up.railway.app\n"
                "Boş bırakırsanız yerel mod (sadece bu bilgisayar) kullanılır.")
        ctk.CTkLabel(self, text=info, anchor="w", text_color="gray60",
                     font=("Segoe UI", 10), justify="left").pack(fill="x", padx=20)

        self.url_entry = ctk.CTkEntry(self, placeholder_text="https://...", width=440)
        self.url_entry.pack(fill="x", **pad)
        self.url_entry.insert(0, CONFIG.get("server_url", ""))

        btn_row = ctk.CTkFrame(self, fg_color="transparent")
        btn_row.pack(fill="x", padx=20, pady=14)

        ctk.CTkButton(btn_row, text="Test Et", width=100, fg_color="gray40",
                      command=self._test).pack(side="left")
        ctk.CTkButton(btn_row, text="İptal", width=90, fg_color="gray40",
                      command=self.destroy).pack(side="right", padx=(8, 0))
        ctk.CTkButton(btn_row, text="Kaydet", width=100,
                      command=self._save).pack(side="right")

    def _test(self):
        url = self.url_entry.get().strip().rstrip("/")
        if not url:
            messagebox.showinfo("Bilgi", "URL boş — yerel mod kullanılacak.", parent=self)
            return
        try:
            import requests
            r = requests.get(url + "/api/tasks", timeout=5)
            messagebox.showinfo("Başarılı", f"Bağlantı başarılı!\n{r.status_code} OK", parent=self)
        except Exception as e:
            messagebox.showerror("Hata", f"Bağlanamadı:\n{e}", parent=self)

    def _save(self):
        CONFIG["server_url"] = self.url_entry.get().strip().rstrip("/")
        save_config(CONFIG)
        messagebox.showinfo("Kaydedildi",
                            "Ayarlar kaydedildi.\nUygulamayı yeniden başlatın.", parent=self)
        self.destroy()


# ─────────────────────────────────────────────
#  Main App
# ─────────────────────────────────────────────
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Görev Planlayıcı")
        self.geometry("1050x700")
        self.minsize(820, 560)
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.data = load_data()
        self._build()
        self._start_notifier()

    def _build(self):
        header = ctk.CTkFrame(self, height=52, corner_radius=0, fg_color="#1a1a2e")
        header.pack(fill="x")
        header.pack_propagate(False)

        mode_indicator = "☁ Bulut" if _is_cloud() else "💻 Yerel"
        ctk.CTkLabel(header, text=f"  Görev Planlayıcı  {mode_indicator}",
                     font=("Segoe UI", 16, "bold")).pack(side="left", padx=8)

        ctk.CTkButton(header, text="Tema", width=70, fg_color="transparent",
                      command=self._toggle_theme).pack(side="right", padx=4)
        ctk.CTkButton(header, text="⚙ Ayarlar", width=100, fg_color="transparent",
                      command=self._open_settings).pack(side="right", padx=4)
        if _is_cloud():
            ctk.CTkButton(header, text="↻ Senkronize Et", width=130,
                          fg_color="transparent",
                          command=self._sync).pack(side="right", padx=4)

        self.tabview = ctk.CTkTabview(self, corner_radius=8)
        self.tabview.pack(fill="both", expand=True, padx=12, pady=(8, 12))

        self.tabview.add("Özet")
        self.tabview.add("Görevler")
        self.tabview.add("Notlar")

        self.dashboard = DashboardTab(self.tabview.tab("Özet"), self.data)
        self.dashboard.pack(fill="both", expand=True)

        self.tasks_tab = TasksTab(self.tabview.tab("Görevler"),
                                  self.data, self._save)
        self.tasks_tab.pack(fill="both", expand=True)

        self.notes_tab = NotesTab(self.tabview.tab("Notlar"),
                                  self.data, self._save)
        self.notes_tab.pack(fill="both", expand=True)

        self.tabview.configure(command=self._on_tab_change)

    def _on_tab_change(self):
        if self.tabview.get() == "Özet":
            self.dashboard.refresh()

    def _save(self):
        if _is_cloud():
            # bulut modunda değişiklikler API üzerinden zaten kaydediliyor;
            # sadece notified cache'i yerel dosyaya yaz
            save_data({"tasks": [], "notes": [],
                       "notified": self.data.get("notified", [])})
        else:
            save_data(self.data)

    def _sync(self):
        """Buluttan verileri çek ve arayüzü güncelle."""
        try:
            fresh = load_data()
            self.data["tasks"] = fresh["tasks"]
            self.data["notes"] = fresh["notes"]
            self.tasks_tab.refresh()
            self.notes_tab.refresh_list()
            self.dashboard.refresh()
            messagebox.showinfo("Senkronize", "Veriler buluttan güncellendi.")
        except Exception as e:
            messagebox.showerror("Hata", f"Senkronizasyon başarısız:\n{e}")

    def _toggle_theme(self):
        mode = ctk.get_appearance_mode()
        ctk.set_appearance_mode("light" if mode == "Dark" else "dark")

    def _open_settings(self):
        SettingsDialog(self)

    def _start_notifier(self):
        NotifierThread(self.data, self._save).start()


if __name__ == "__main__":
    app = App()
    app.mainloop()
