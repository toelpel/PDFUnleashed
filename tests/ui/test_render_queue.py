"""What the page canvas asks the worker to render, and what it stops asking for."""

from pdfunleashed.infrastructure.worker.client import WorkerClient
from pdfunleashed.ui.canvas import PageCanvas


class Queue:
    """Takes requests like the worker client, without ever answering them."""

    def __init__(self):
        self.jobs: list[tuple[str, int, object, object]] = []  # op, page, tag, group

    def request(self, op, args, done, failed=None, *, tag=None, group=None, **_how):
        self.jobs.append((op, args.get("page"), tag, group))

    def cancel(self, group):
        self.jobs = [j for j in self.jobs if j[3] != group]

    def cancel_except(self, group, wanted):
        mine = [j for j in self.jobs if j[3] == group and j[2] is not None]
        dropped = {j[2] for j in mine if j[2] not in wanted}
        self.jobs = [j for j in self.jobs if j[3] != group or j[2] not in dropped]
        return dropped

    def renders(self) -> set[int]:
        return {page for op, page, *_ in self.jobs if op == "render"}


def test_scrolling_on_drops_renders_nobody_sees(qtbot):
    """On pages that take long to draw, the page arrived at must not wait for those passed."""
    queue = Queue()
    canvas = PageCanvas(queue, "s")
    qtbot.addWidget(canvas)
    canvas.resize(800, 600)
    canvas.show()
    canvas.set_pages([{"id": f"{n}.1", "w": 595, "h": 842, "rotation": 0} for n in range(40)])
    canvas._request_visible()
    assert 0 in queue.renders()
    canvas.go_to_page(30)
    canvas._request_visible()
    assert 30 in queue.renders()
    assert 0 not in queue.renders()
    canvas.go_to_page(0)  # forgotten as asked for: it is asked for again
    canvas._request_visible()
    assert 0 in queue.renders()


def test_worker_drops_only_waiting_jobs_of_the_group(qtbot, qapp):
    worker = WorkerClient()
    answered = []

    def ask(tag, group="g"):
        worker.request("names", {"session": "none"}, lambda *_: None,
                       lambda _code, _m: answered.append(tag), group=group, tag=tag)  # fmt: skip

    for tag in ("running", "old", "wanted", None):
        ask(tag)
    ask("other group", group="h")
    assert worker.cancel_except("g", {"wanted"}) == {"old"}
    qtbot.waitUntil(lambda: len(answered) == 4, timeout=15000)
    assert sorted(answered, key=str) == sorted(["running", "wanted", None, "other group"], key=str)
    worker.shutdown()
