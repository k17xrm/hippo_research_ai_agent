"""Research topics run through the orchestrated Planner → Search → Analysis workflow."""

from textual import on, work
from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.widgets import Footer, Header, Input, Label, RichLog, Static

from agents.planner import PlannerError
from agents.search import SearchError
from rich.markup import escape
from config.settings import Settings
from core.events import AgentEvent
from core.orchestrator import ResearchOrchestrator
from llm.client import LLMError, create_llm_client
from ui.tui.widgets import AgentCard
from ui.analysis_results import analysis_lines, critic_lines
from ui.search_results import availability_lines, filter_text, relevance_summary, review_text, visible_papers


class ResearchHippoApp(App[None]):
    CSS_PATH = "theme.tcss"
    TITLE = "Research Hippo"
    SUB_TITLE = "Multi-Agent Research Assistant"

    def __init__(self, mock: bool = False, *, paper_pdfs=None) -> None:
        super().__init__()
        self.mock = mock
        self.paper_pdfs = paper_pdfs

    def compose(self) -> ComposeResult:
        yield Header()
        yield Label(f"MODE: {'DEMO | PLANNER' if self.mock else 'LIVE | PLANNER + SEARCH + ANALYSIS + CRITIC'}", id="mode")
        yield Label("RESEARCH TOPIC", classes="section-title")
        yield Input(placeholder="Enter a research topic and press Enter", id="topic")
        yield Label("AGENT WORKSPACE", classes="section-title")
        yield AgentCard(id="planner-card")
        yield Label("RESEARCH DECOMPOSITION", classes="section-title")
        with VerticalScroll(id="results"):
            yield Static("Submit a topic to generate a research plan." if self.mock else "Submit a topic to plan research and search for papers.", id="result-content")
        yield Label("ACTIVITY LOG", classes="section-title")
        yield RichLog(id="activity", markup=True, max_lines=100)
        yield Footer()

    def on_mount(self) -> None:
        """Put the typing cursor in the topic field when the app opens."""
        self.query_one("#topic", Input).focus()

    @on(Input.Submitted, "#topic")
    def submit_topic(self, event: Input.Submitted) -> None:
        query = event.value.strip()
        if not query:
            self.query_one("#activity", RichLog).write("[red]Research topic must not be empty.[/red]")
            return
        event.input.disabled = True
        self.run_research(query)

    def receive_event(self, event: AgentEvent) -> None:
        self.call_from_thread(self._apply_event, event)

    def _apply_event(self, event: AgentEvent) -> None:
        self.query_one(AgentCard).show_event(event)
        time = event.timestamp.astimezone().strftime("%H:%M:%S")
        self.query_one("#activity", RichLog).write(
            f"[dim]{time}[/dim] [bright_magenta][{event.agent.title()}][/bright_magenta] {escape(event.message)}"
        )

    def _reset_topic_input(self) -> None:
        """Re-enable the submitted topic so it can be refined and rerun."""
        topic = self.query_one("#topic", Input)
        topic.disabled = False
        topic.focus()

    @work(thread=True, exclusive=True, group="research")
    def run_research(self, query: str) -> None:
        import asyncio

        try:
            settings = Settings.from_env()
            client = create_llm_client(settings, mock=self.mock)
            state = asyncio.run(ResearchOrchestrator(client, self.receive_event, enable_search=not self.mock, settings=settings,
                                                     paper_pdfs=self.paper_pdfs, auto_analyze=not self.mock).run(query))
            assert state.research_plan is not None
            lines = [f"[bold magenta]GOAL[/bold magenta]\n{escape(state.research_plan.research_goal)}\n"]
            for index, task in enumerate(state.research_plan.tasks, start=1):
                lines.append(f"[bold]{index:02d}. {escape(task.title)}[/bold]\n    {escape(task.objective)}")
            if state.search_performed:
                lines.append(f"[bold magenta]PAPER CANDIDATES: {len(state.papers)} unique papers[/bold magenta]")
                lines.append(escape(relevance_summary(state.papers)))
                lines.extend(escape(line) for line in availability_lines(state))
                for result in state.search_results:
                    lines.append(escape(f"{result.task_id}: API {result.status}; {len(result.papers)} papers; {filter_text(result)}\nQueries: {' | '.join(result.queries)}"))
                if state.papers:
                    lines.extend(escape(line) for line in analysis_lines(state))
                    lines.extend(escape(line) for line in critic_lines(state))
                visible = visible_papers(state.papers)
                for index, paper in enumerate(visible[:20], 1):
                    sources = ', '.join(dict.fromkeys(origin.source.value for origin in paper.provenance))
                    lines.append(escape(f"{index}. {paper.title} ({paper.year or 'unknown'})\n게재처: {paper.venue or '정보 없음'}\n{review_text(paper)}\n검색 경로: {sources} | {', '.join(paper.matched_task_ids)}\n{paper.url or ''}"))
                if len(visible) < len(state.papers):
                    lines.append(f"제외 {len(state.papers) - len(visible)}건은 추천 목록에서 숨겼으며 상태 기록에 보존했습니다.")
                if not state.papers:
                    lines.append("No paper candidates found. See activity log for source failures.")
                for warning in state.warnings:
                    lines.append(f"[yellow]{escape(warning)}[/yellow]")
                for warning in state.relevance_warnings:
                    lines.append(f"[yellow]Review: {escape(warning)}[/yellow]")
                if state.error_message:
                    lines.append(f"[red]{escape(state.error_message)}[/red]")
                if len(visible) > 20:
                    lines.append(f"Showing 20/{len(visible)} candidates. CLI --output saves the full session.")
                lines.append("[dim]Search 관련성은 제목·초록을 바탕으로 판정합니다. Analysis 원문 결과는 PDF를 읽은 논문에만 표시합니다.[/dim]")
            else:
                lines.append("\n[dim]Planning output only; no literature search has been performed.[/dim]")
            self.call_from_thread(
                self.query_one("#result-content", Static).update, "\n\n".join(lines)
            )
        except (LLMError, PlannerError, SearchError) as exc:
            self.call_from_thread(
                self.query_one("#activity", RichLog).write, f"[bold red]Error: {escape(str(exc))}[/bold red]"
            )
        finally:
            self.call_from_thread(self._reset_topic_input)


def start_tui(mock: bool = False, *, paper_pdfs=None) -> None:
    ResearchHippoApp(mock=mock, paper_pdfs=paper_pdfs).run()
