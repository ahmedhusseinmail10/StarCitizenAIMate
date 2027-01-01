"""Review local screenshots without moving or editing any capture."""
import csv
import io
from pathlib import Path
from tempfile import NamedTemporaryFile
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk
from prompt_detector import FIELDS, LABELS, data_dir, inventory


def save_review(path, original, rows):
    if path.read_bytes() != original:
        raise ValueError("Sheet changed elsewhere. Reopen the reviewer before saving.")
    with NamedTemporaryFile("w", encoding="utf8", newline="", dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        writer = csv.DictWriter(stream, FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return path.read_bytes()


def open_review(parent):
    from tkinter import messagebox
    base = data_dir()
    path = base / "prompt-review.csv"
    try:
        inventory(base)
        if not path.exists():
            messagebox.showinfo("Review captures", "Save a training example with F8 first.", parent=parent)
            return
        original = path.read_bytes()
        rows = list(csv.DictReader(io.StringIO(original.decode("utf-8-sig"))))
    except (OSError, ValueError, csv.Error) as exc:
        messagebox.showerror("Review captures", str(exc), parent=parent)
        return
    if not rows:
        return
    window = tk.Toplevel(parent)
    window.title("Review local training captures")
    window.transient(parent.winfo_toplevel())
    preview = ttk.Label(window)
    preview.pack()
    status, name = tk.StringVar(window), tk.StringVar(window)
    ttk.Label(window, textvariable=name).pack()
    ttk.Label(window, textvariable=status).pack()
    form = ttk.Frame(window)
    form.pack()
    label, event, split = (tk.StringVar(window) for _ in range(3))
    for column, (caption, var, choices) in enumerate((
            ("Reviewed class", label, LABELS), ("Distinct event ID", event, None),
            ("Session split", split, ("train", "holdout")))):
        ttk.Label(form, text=caption).grid(row=0, column=column)
        field = (ttk.Combobox(form, textvariable=var, values=choices, state="readonly")
                 if choices else ttk.Entry(form, textvariable=var))
        field.grid(row=1, column=column)
    buttons = ttk.Frame(window)
    buttons.pack()
    index = next((i for i, row in enumerate(rows) if not row["reviewed_label"]), 0)

    def show(delta=0):
        nonlocal index
        index = max(0, min(len(rows)-1, index + delta))
        row = rows[index]
        name.set(f"{index+1}/{len(rows)} · {row['image']}")
        label.set(row["reviewed_label"] or row["suggested"])
        event.set(row["event"])
        split.set(row["split"])
        preview.configure(image="")
        status.set("")
        try:
            root = (base / "party-captures").resolve()
            image_path = (root / row["image"]).resolve()
            image_path.relative_to(root)
            with Image.open(image_path) as frame:
                width, height = frame.size
                frame.thumbnail((min(1000, window.winfo_screenwidth()-60),
                                 max(150, window.winfo_screenheight()-340)))
                photo = ImageTk.PhotoImage(frame, master=window)
            preview.configure(image=photo)
            preview.image = photo
            preview.bind("<Motion>", lambda e: status.set(
                f"Native pixel {e.x*width//photo.width()}, {e.y*height//photo.height()} · frame {width} × {height}"))
        except (OSError, ValueError) as exc:
            status.set(str(exc))

    def save():
        nonlocal original
        if label.get() not in LABELS or not event.get().strip() or split.get() not in ("train", "holdout"):
            status.set("Choose a class and split, and enter the event ID.")
            return
        updated = dict(rows[index], reviewed_label=label.get(), event=event.get().strip(), split=split.get())
        try:
            new_rows = list(rows)
            new_rows[index] = updated
            original = save_review(path, original, new_rows)
        except (OSError, ValueError) as exc:
            status.set(str(exc))
            return
        rows[index] = updated
        show(1)
        status.set("Review saved locally")
    for caption, action in (("Previous", lambda: show(-1)), ("Skip", lambda: show(1)), ("Save review and advance", save)):
        ttk.Button(buttons, text=caption, command=action).pack(side="left")
    show()
