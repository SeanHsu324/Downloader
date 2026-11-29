'''下載佇列：排隊、同時下載數量、暫停 / 繼續 / 取消。

所有狀態都只在主執行緒修改：DownloadJob 的回呼（背景執行緒）
先經過 dispatch（介面層的 call_in_ui）才進入這裡。
'''

import itertools

from . import download as engine
from .download import Progress

WAITING = "waiting"
RUNNING = "running"
PAUSING = "pausing"
PAUSED = "paused"
CANCELLING = "cancelling"
DONE = "done"
PARTIAL = "partial"
FAILED = "failed"
CANCELLED = "cancelled"

ACTIVE_STATES = {WAITING, RUNNING, PAUSING, CANCELLING}
FINISHED_STATES = {DONE, PARTIAL, FAILED, CANCELLED}

_RESULT_TO_STATE = {
    engine.STATUS_SUCCESS: DONE,
    engine.STATUS_PARTIAL: PARTIAL,
    engine.STATUS_FAILED: FAILED,
    engine.STATUS_CANCELLED: CANCELLED,
    engine.STATUS_PAUSED: PAUSED,
}

_ids = itertools.count(1)


class QueueItem:
    def __init__(self, request):
        self.id = next(_ids)
        self.request = request
        self.state = WAITING
        self.progress = Progress()
        self.result = None
        self.job = None
        self.paused_job = None   # 暫停時保留，取消時用來刪除 .part

    @property
    def title(self) -> str:
        return self.request.title or self.request.url


class DownloadQueue:
    """on_change(item)：項目狀態或進度改變；on_finished(item)：項目結束（完成/失敗/取消）。"""

    def __init__(self, dispatch, max_concurrent=lambda: 2, on_change=None, on_finished=None):
        self.dispatch = dispatch
        self.max_concurrent = max_concurrent
        self.on_change = on_change or (lambda item: None)
        self.on_finished = on_finished or (lambda item: None)
        self.items = []

    # --- 查詢 ---

    @property
    def running(self):
        return [i for i in self.items if i.state in (RUNNING, PAUSING, CANCELLING)]

    @property
    def active(self):
        return [i for i in self.items if i.state in ACTIVE_STATES]

    def find_active_url(self, url):
        return next((i for i in self.items if i.request.url == url and i.state in ACTIVE_STATES | {PAUSED}), None)

    # --- 操作 ---

    def add(self, request) -> QueueItem:
        item = QueueItem(request)
        self.items.append(item)
        self.on_change(item)
        self._pump()
        return item

    def pause(self, item):
        if item.state == RUNNING and item.job:
            item.state = PAUSING
            item.job.pause()
        elif item.state == WAITING:
            item.state = PAUSED
        self.on_change(item)
        self._pump()

    def resume(self, item):
        if item.state in (PAUSED, FAILED, CANCELLED, PARTIAL):
            # 暫停後繼續會從原進度接續；其他情況從頭開始
            item.progress = Progress(percent=item.progress.percent) if item.state == PAUSED else Progress()
            item.state = WAITING
            item.result = None
            self.on_change(item)
            self._pump()

    def cancel(self, item):
        if item.state in (RUNNING, PAUSING) and item.job:
            item.state = CANCELLING
            item.job.cancel()
        elif item.state in (WAITING, PAUSED):
            if item.paused_job is not None:
                item.paused_job.discard_partial_files()
                item.paused_job = None
            item.result = None      # 尚未開始或暫停中取消：不留下下載結果
            item.state = CANCELLED
            self.on_finished(item)
        self.on_change(item)
        self._pump()

    def cancel_all(self):
        for item in list(self.items):
            if item.state in ACTIVE_STATES | {PAUSED}:
                self.cancel(item)

    def remove(self, item):
        if item.state in ACTIVE_STATES:
            return
        self.items.remove(item)
        self.on_change(None)

    def clear_finished(self):
        self.items = [i for i in self.items if i.state not in FINISHED_STATES]
        self.on_change(None)

    # --- 內部 ---

    def _pump(self):
        """有空位就啟動下一個排隊中的項目。"""
        limit = max(1, int(self.max_concurrent()))
        for item in self.items:
            if len(self.running) >= limit:
                break
            if item.state == WAITING:
                self._start(item)

    def _start(self, item):
        item.paused_job = None
        item.state = RUNNING
        item.job = engine.DownloadJob(
            item.request,
            on_progress=lambda p, item=item: self.dispatch(self._on_progress, item, p),
            on_done=lambda r, item=item: self.dispatch(self._on_done, item, r),
        )
        self.on_change(item)
        item.job.start()

    def _on_progress(self, item, progress):
        if item.state == RUNNING:
            # 續傳剛開始時 yt-dlp 還在解析，先沿用原本的百分比，避免看起來像從 0 重新開始
            if progress.stage == "解析中" and not progress.percent and not progress.item_count:
                progress.percent = item.progress.percent
            item.progress = progress
            self.on_change(item)

    def _on_done(self, item, result):
        item.paused_job = item.job if result.status == engine.STATUS_PAUSED else None
        item.job = None
        item.result = result
        item.state = _RESULT_TO_STATE.get(result.status, FAILED)
        self.on_change(item)
        if item.state in FINISHED_STATES:
            self.on_finished(item)
        self._pump()
