"""명령어 없이 Jetson 실험을 하는 노트북용 앱.

전원 모드 바꾸기, 측정, 결과 비교, 공유용 웹 페이지 만들기를 한다.
오래 걸리는 일은 다른 스레드에서 하고, 화면은 tkinter가 도는 스레드에서만 바꾼다 (Android의 UI 스레드와 같다).
"""
import ctypes
import queue
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, simpledialog, ttk
from pathlib import Path

# 설치 파일의 Python은 다른 Python과 섞이지 않게 막혀 있어 이 파일의 폴더를 스스로 찾지 않는다(launch.pyw와 같다).
# 보드 접속, 주소, 데이터 폴더는 Jetson Ops의 공용 모듈(tools/ops)을 쓴다. 실험실 → 공용 모듈 한쪽으로만 기댄다
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "ops")]

import measure  # noqa: E402
import share  # noqa: E402

# 이름: (목표 FPS, CPU 코어, 설명). FPS 0은 쉬지 않고 돌린다는 뜻
PRESETS = {
    "최대 속도": (0, 0, "쉬지 않고 추론한다. 모델이나 전원 모드의 최대 속도를 비교할 때"),
    "카메라처럼 30 FPS": (30, 0, "1초에 30번만 추론한다. 실제로 쓸 때의 지연을 볼 때"),
    "30 FPS + CPU 4코어": (30, 4, "다른 작업이 CPU를 함께 쓰는 상황을 흉내 낸다"),
    "최악 조건": (0, 6, "GPU와 CPU를 모두 채운다. 열과 과전류를 볼 때. 10분을 권한다"),
}
DURATIONS = {"30초": 30, "1분": 60, "10분": 600}
TABLE = [("date", "날짜", 125), ("mode", "전원 모드", 105), ("condition", "조건", 160), ("model", "모델", 105), ("seconds", "시간", 55),
         ("mean", "평균 ms", 70), ("p99", "p99 ms", 70), ("max", "최대 ms", 70), ("fps", "FPS", 50),
         ("clock", "GPU MHz", 75), ("power", "전력 W", 65), ("temp", "온도 °C", 80), ("overcurrent", "과전류", 60)]
STATUS_EVERY_MS = 20_000
# Jetson Ops(tools/ops/ui/style.css)의 밝은 화면과 같은 색. 흰 바탕, 먹색이 주색, 색은 상태에만 쓴다
PAGE, RAIL, TEXT, DIM, LINE, ACCENT, TRACK = "#ffffff", "#f7f7f7", "#1a1a1a", "#5c5c5c", "#dedede", "#1f1f1f", "#e4e4e4"
OK, BAD = "#13703d", "#b3261e"
FONT = "맑은 고딕"


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Jetson 실험실")
        self.scale = self.winfo_fpixels("1i") / 96  # 윈도우 화면 배율. 픽셀로 적는 크기에 곱한다
        width = min(self._px(1120), self.winfo_screenwidth() - 40)
        height = min(self._px(760), self.winfo_screenheight() - 120)
        self.geometry(f"{width}x{height}+20+20")
        self.minsize(min(self._px(900), width), min(self._px(600), height))
        self.messages = queue.Queue()  # 다른 스레드가 화면에 시킬 일
        self.address = measure.load_address()
        self.working = False  # 모드 변경이나 측정 중
        self.measuring = False
        self.stopping = False
        self.checking = False
        self._build()
        self._show_results()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.after(100, self._run_messages)
        self.after(200, self._first_run)

    # --- 화면 만들기 ---

    def _px(self, size):
        return round(size * self.scale)

    def _style(self):
        """윈도우 기본 회색 대신 흰 바탕과 먹색. clam 테마가 색을 바꿀 수 있는 곳이 가장 많다."""
        self.configure(background=PAGE)
        style = ttk.Style(self)
        style.theme_use("clam")
        pad = (self._px(14), self._px(6))
        style.configure(".", font=(FONT, 10), background=PAGE, foreground=TEXT, bordercolor=LINE, lightcolor=PAGE,
                        darkcolor=PAGE, troughcolor=TRACK, focuscolor=ACCENT, selectbackground=ACCENT, selectforeground=PAGE)
        style.configure("Big.TLabel", font=(FONT, 15, "bold"))
        style.configure("Dim.TLabel", foreground=DIM)
        style.configure("TLabelframe", background=PAGE, bordercolor=LINE, relief="solid", borderwidth=1)
        style.configure("TLabelframe.Label", background=PAGE, foreground=DIM, font=(FONT, 10, "bold"))
        style.configure("TButton", font=(FONT, 10, "bold"), background=PAGE, bordercolor=LINE, padding=pad, relief="solid")
        style.map("TButton", bordercolor=[("active", ACCENT)], background=[("active", PAGE), ("pressed", RAIL)],
                  foreground=[("disabled", "#a8a8a8")])
        style.configure("Main.TButton", background=ACCENT, foreground=PAGE, bordercolor=ACCENT)
        style.map("Main.TButton", background=[("disabled", TRACK), ("active", "#3a3a3a")], foreground=[("disabled", "#8a8a8a")])
        style.configure("TRadiobutton", background=PAGE, indicatorbackground=PAGE, indicatorforeground=ACCENT,
                        indicatorsize=self._px(13), indicatormargin=(0, 0, self._px(8), 0))
        style.map("TRadiobutton", background=[("active", PAGE)], indicatorbackground=[("selected", PAGE)])
        style.configure("TCombobox", fieldbackground=PAGE, background=PAGE, arrowcolor=TEXT, arrowsize=self._px(13), padding=self._px(4))
        style.map("TCombobox", fieldbackground=[("readonly", PAGE)], selectbackground=[("readonly", PAGE)],
                  selectforeground=[("readonly", TEXT)])
        style.configure("Horizontal.TProgressbar", background=ACCENT, troughcolor=TRACK, bordercolor=TRACK, thickness=self._px(8))
        style.configure("Treeview", rowheight=self._px(28), background=PAGE, fieldbackground=PAGE, bordercolor=LINE)
        style.configure("Treeview.Heading", background=RAIL, foreground=DIM, font=(FONT, 10, "bold"), relief="flat", bordercolor=LINE)
        style.map("Treeview.Heading", background=[("active", TRACK)])
        style.map("Treeview", background=[("selected", ACCENT)], foreground=[("selected", PAGE)])
        style.configure("TScrollbar", background=RAIL, troughcolor=PAGE, bordercolor=PAGE, arrowcolor=DIM)

    def _build(self):
        self._style()
        page = ttk.Frame(self, padding=20)
        page.pack(fill="both", expand=True)

        top = ttk.LabelFrame(page, text="보드", padding=12)
        top.pack(fill="x")
        ttk.Button(top, text="보드 주소", command=self._ask_address).pack(side="right")
        self.mode_buttons = {}
        for mode in reversed(measure.POWER_MODES):
            button = ttk.Button(top, text=f"{mode}로 바꾸기", command=lambda m=mode: self._change_mode(m), state="disabled")
            button.pack(side="right", padx=(0, 8))
            self.mode_buttons[mode] = button
        self.status = ttk.Label(top, text="확인하는 중", style="Big.TLabel")  # 좁으면 버튼 대신 이 글자가 잘리게 마지막에 놓는다
        self.status.pack(side="left")

        run = ttk.LabelFrame(page, text="실험", padding=12)
        run.pack(fill="x", pady=12)
        self.preset = tk.StringVar(value="카메라처럼 30 FPS")
        for row, (name, (_, _, description)) in enumerate(PRESETS.items()):
            ttk.Radiobutton(run, text=name, value=name, variable=self.preset).grid(row=row, column=0, sticky="w", pady=2)
            ttk.Label(run, text=description, style="Dim.TLabel").grid(row=row, column=1, sticky="w", padx=16)
        controls = ttk.Frame(run)
        controls.grid(row=len(PRESETS), column=0, columnspan=2, sticky="ew", pady=(12, 0))
        run.columnconfigure(1, weight=1)
        ttk.Label(controls, text="시간").pack(side="left")
        self.duration = ttk.Combobox(controls, values=list(DURATIONS), state="readonly", width=6)
        self.duration.set("30초")
        self.duration.pack(side="left", padx=8)
        self.start_button = ttk.Button(controls, text="측정 시작", command=self._start, state="disabled", style="Main.TButton")
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(controls, text="멈추기", command=self._stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        self.progress = ttk.Progressbar(controls, length=self._px(260))
        self.progress.pack(side="left", padx=8)
        self.message = ttk.Label(run, text="")
        self.message.grid(row=len(PRESETS) + 1, column=0, columnspan=2, sticky="w", pady=(8, 0))

        bottom = ttk.LabelFrame(page, text="결과 (여러 개를 고르려면 Ctrl을 누르고 클릭)", padding=12)
        bottom.pack(fill="both", expand=True)
        actions = ttk.Frame(bottom)
        actions.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(actions, text="고른 결과로 보고서 만들기", command=self._share, style="Main.TButton").pack(side="left")
        ttk.Label(actions, text="보드 주소와 계정은 들어가지 않습니다", style="Dim.TLabel").pack(side="left", padx=12)
        self.table = ttk.Treeview(bottom, columns=[key for key, _, _ in TABLE], show="headings", selectmode="extended")
        for key, label, width in TABLE:
            self.table.heading(key, text=label)
            self.table.column(key, width=self._px(width), minwidth=self._px(width), anchor="w")
        bar = ttk.Scrollbar(bottom, command=self.table.yview)
        across = ttk.Scrollbar(bottom, orient="horizontal", command=self.table.xview)
        self.table.configure(yscrollcommand=bar.set, xscrollcommand=across.set)
        bar.pack(side="right", fill="y")
        across.pack(side="bottom", fill="x")
        self.table.pack(fill="both", expand=True)

    # --- 다른 스레드와 주고받기 ---

    def _in_background(self, work, done):
        """work는 다른 스레드에서, done(결과, 오류)은 화면 스레드에서 실행한다."""
        def run():
            try:
                result, error = work(), None
            except Exception as problem:  # 화면이 멈춘 채로 남지 않게 모든 오류를 알린다
                result, error = None, problem
            self.messages.put(lambda: done(result, error))
        threading.Thread(target=run, daemon=True).start()

    def _run_messages(self):
        while not self.messages.empty():
            self.messages.get()()
        self.after(100, self._run_messages)

    # --- 보드 상태 ---

    def _first_run(self):
        if not self.address:
            self._ask_address()
        self._check_status()
        self.after(STATUS_EVERY_MS, self._check_regularly)

    def _check_regularly(self):
        self._check_status()
        self.after(STATUS_EVERY_MS, self._check_regularly)

    def _check_status(self):
        # 측정 중에는 확인하지 않는다. 확인하는 일도 보드의 CPU를 써서 결과를 흔든다
        if self.working or self.checking or not self.address:
            return
        self.checking = True
        address = self.address
        self._in_background(lambda: measure.read_status(address), self._show_status)

    def _show_status(self, status, error):
        self.checking = False
        if self.working:
            return
        if error:
            self.status.configure(text="연결 안 됨", foreground=BAD)
            self.message.configure(text=str(error).splitlines()[0])
            self._enable(False)
            return
        self.status.configure(foreground=TEXT, text=f"{status['mode']}   {status['temp_c']:.0f} °C" + ("   다른 측정이 도는 중" if status["busy"] else ""))
        if self.message.cget("text").startswith("보드"):
            self.message.configure(text="")
        self._enable(not status["busy"], status["mode"])

    def _enable(self, ready, mode=None):
        self.start_button.configure(state="normal" if ready else "disabled")
        for name, button in self.mode_buttons.items():
            button.configure(state="normal" if ready and name != mode else "disabled")

    def _ask_address(self):
        if self.working:
            return
        address = simpledialog.askstring("보드 주소", "계정@주소", initialvalue=self.address, parent=self)
        if not address:
            return
        try:
            measure.save_address(address.strip())
        except measure.BoardError as error:
            messagebox.showerror("보드 주소", str(error), parent=self)
            return
        self.address = address.strip()
        self._check_status()

    # --- 전원 모드 ---

    def _change_mode(self, mode):
        password = simpledialog.askstring(
            "전원 모드", f"{mode}로 바꿉니다.\n보드 계정의 비밀번호 (저장하지 않습니다)", show="●", parent=self)
        if not password:
            return
        self.working = True
        self._enable(False)
        self.message.configure(text=f"{mode}로 바꾸는 중")
        address = self.address
        self._in_background(lambda: measure.change_power_mode(address, mode, password), lambda _, error: self._mode_changed(mode, error))

    def _mode_changed(self, mode, error):
        self.working = False
        self.message.configure(text="" if error else f"{mode}로 바꿨습니다")
        if error:
            messagebox.showerror("전원 모드", str(error), parent=self)
        self._check_status()

    # --- 측정 ---

    def _start(self):
        fps, cpu, _ = PRESETS[self.preset.get()]
        seconds = DURATIONS[self.duration.get()]
        self.working = self.measuring = True
        self.stopping = False
        self._enable(False)
        self.stop_button.configure(state="normal")
        self.progress.configure(maximum=seconds + 15, value=0)  # 준비 시간 약 15초
        self.started = time.monotonic()
        self.message.configure(text="측정 중. 보드에 접속하지 마세요")
        address = self.address

        def work():
            # 다른 사람이 그 사이 시작했을 수 있으므로 시작 직전에 다시 본다
            if measure.read_status(address)["busy"]:
                raise measure.BoardError("보드에서 이미 다른 측정이 돌고 있습니다.")
            process = measure.start_bench(address, fps, cpu, seconds)
            output = process.communicate()[0]
            if process.returncode != 0:
                raise measure.BoardError(output.strip()[-800:] or "측정에 실패했습니다.")
        self._in_background(work, self._finished)
        self._tick()

    def _tick(self):
        if self.measuring:
            self.progress.configure(value=min(time.monotonic() - self.started, float(self.progress["maximum"]) * 0.98))
            self.after(500, self._tick)

    def _stop(self):
        self.stopping = True
        self.stop_button.configure(state="disabled")
        self.message.configure(text="멈추는 중")
        address = self.address
        self._in_background(lambda: measure.stop_bench(address), self._stop_sent)

    def _stop_sent(self, _, error):
        if error and self.measuring:
            self.stopping = False
            self.stop_button.configure(state="normal")
            self.message.configure(text="멈추지 못했습니다. 다시 눌러 주세요")

    def _finished(self, _, error):
        self.working = self.measuring = False
        self.stop_button.configure(state="disabled")
        self.progress.configure(value=0)
        if self.stopping and error:
            self.message.configure(text="멈췄습니다. 결과는 남기지 않았습니다")
        elif error:
            self.message.configure(text="실패")
            messagebox.showerror("측정", str(error), parent=self)
        else:
            self.message.configure(text="끝났습니다. 맨 위가 이번 결과입니다")
            self._show_results()
            first = self.table.get_children()[:1]
            self.table.selection_set(first)
        self._check_status()

    # --- 결과 ---

    def _show_results(self):
        self.results = {item["file"]: item for item in measure.load_results()}
        self.table.delete(*self.table.get_children())
        for name, item in self.results.items():
            self.table.insert("", "end", iid=name, values=[item[key] for key, _, _ in TABLE])

    def _share(self):
        chosen = [self.results[name] for name in self.table.selection()]
        if not chosen:
            messagebox.showinfo("공유", "표에서 결과를 먼저 골라 주세요.", parent=self)
            return
        self.message.configure(text="브라우저에서 제목과 설명을 적고 '만들기'를 누르세요.")

        def done(path, error):
            if error:
                messagebox.showerror("보고서", f"보고서를 만들지 못했습니다.\n{error}", parent=self)
                return self.message.configure(text="보고서를 만들지 못했습니다.")
            self.message.configure(text=f"보고서를 만들었습니다. 브라우저의 '보고서 다운로드'로 저장하세요. (사본: {path})" if path else "보고서 만들기를 취소했습니다.")
        self._in_background(lambda: share.ask_in_browser(chosen, webbrowser.open), done)

    def _close(self):
        if self.measuring and not messagebox.askyesno(
                "종료", "측정이 보드에서 계속 돌 수 있습니다. 먼저 '멈추기'를 누르는 것이 좋습니다.\n그래도 닫을까요?", parent=self):
            return
        self.destroy()


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # 배율을 쓰는 화면에서 글자가 흐려지지 않게
    except (AttributeError, OSError):
        pass
    App().mainloop()
