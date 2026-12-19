"""Harmless built-in Windows acceptance fixture. Never launches other programs.

A deliberately large visible OCR label and a changing local counter provide
a repeatable end-to-end check of pointer targeting on the user's laptop.
"""
import tkinter as tk


def main():
    root = tk.Tk()
    root.title("PersonalOS Visual Probe")
    root.geometry("620x420+120+120")
    root.minsize(560,360)
    root.configure(bg="#f5f7fa")
    count = 0

    tk.Label(root,text="Visual action test",font=("Segoe UI",22,"bold"),
             bg="#f5f7fa",fg="#172333").pack(pady=(30,8))
    tk.Label(root,text="Approve a single click on the visible test button.",
             bg="#f5f7fa",fg="#435267",font=("Segoe UI",12)).pack()
    status=tk.Label(root,text="Click count: 0",font=("Segoe UI",18,"bold"),
                    bg="#e7ecf2",fg="#172333",width=23,height=3)
    status.pack(side="bottom",pady=24)

    def clicked():
        nonlocal count
        count += 1
        status.configure(text=f"Click count: {count}",bg="#c6f0d1" if count%2 else "#d1e3fc")

    button=tk.Button(root,text="Run Probe",font=("Segoe UI",22,"bold"),bg="#ffffff",fg="#172333",
                     activebackground="#ffffff",activeforeground="#172333",
                     highlightthickness=0,bd=2,padx=28,pady=14,command=clicked)
    button.pack(expand=True)
    root.mainloop()


if __name__=="__main__":
    main()
