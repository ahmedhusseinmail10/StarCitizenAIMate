"""Standalone repeated Tk initialization diagnostic; no retries."""
import gc
import tkinter as tk

def main():
    failed = 0
    for i in range(1, 51):
        root = None
        try:
            root = tk.Tk()
            root.withdraw()
            root.update_idletasks()
            root.update()
        except Exception as exc:
            failed += 1
            print(f'{i}: FAIL {exc!r}')
        else:
            print(f'{i}: PASS')
        finally:
            if root is not None:
                root.destroy()
            del root
            gc.collect()
    print(f'{50-failed}/50 passed')
    return int(bool(failed))

if __name__ == '__main__':
    raise SystemExit(main())
