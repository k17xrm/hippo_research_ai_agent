"""Rich command-line interface."""

import asyncio
import json
from pathlib import Path

from rich.align import Align
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from agents.planner import PlannerError
from agents.analyst import AnalystAgent
from ui.analysis_results import critic_lines
from agents.search import SearchError
from config.settings import Settings
from core.events import AgentEvent
from core.orchestrator import ResearchOrchestrator
from core.state import ResearchState
from core.events import AgentStatus
from llm.client import LLMError, create_llm_client
from schemas.research import ResearchPlan
from schemas.analysis import PaperAnalysis
from ui.search_results import availability_lines, filter_text, relevance_summary, review_text, visible_papers


def render_plan(console: Console, plan: ResearchPlan, *, searched: bool = False) -> None:
    console.print(Panel(plan.research_goal, title="RESEARCH GOAL", border_style="magenta"))
    table = Table(title="RESEARCH DECOMPOSITION", expand=True, show_lines=True)
    table.add_column("#", width=4, style="bright_magenta")
    table.add_column("Task", style="bold")
    table.add_column("Objective")
    for index, task in enumerate(plan.tasks, start=1):
        table.add_row(f"{index:02d}", task.title, task.objective)
    console.print(table)
    if not searched:
        console.print("[dim]Planning output only; no literature search has been performed.[/dim]")


def render_search(console: Console, state: ResearchState) -> None:
    console.print(f"\n[bold]PAPER CANDIDATES: {len(state.papers)} unique papers[/bold]")
    console.print(Text(relevance_summary(state.papers)))
    for line in availability_lines(state):
        console.print(Text(line))
    for result in state.search_results:
        console.print(Text(f"{result.task_id}: API {result.status}; {len(result.papers)} papers; {filter_text(result)}; queries: {' | '.join(result.queries)}"))
    table = Table(show_lines=True)
    for name in ("#", "Title", "Year", "Venue", "Relevance / Reason", "Sources / Tasks", "URL"):
        table.add_column(name)
    visible = visible_papers(state.papers)
    for index, paper in enumerate(visible[:20], 1):
        sources = ", ".join(dict.fromkeys(origin.source.value for origin in paper.provenance))
        table.add_row(str(index), Text(paper.title), str(paper.year or "unknown"), Text(paper.venue or "unknown"), Text(review_text(paper)), Text(f"{sources}\n{', '.join(paper.matched_task_ids)}"), Text(str(paper.url or "")))
    console.print(table)
    if len(visible) > 20:
        console.print(f"Showing 20/{len(visible)} candidates; use --output to retain all results.")
    if len(visible) < len(state.papers):
        console.print(f"Excluded from recommendations: {len(state.papers) - len(visible)}; retained with reasons in session JSON.")
    if not state.papers and not state.error_message:
        console.print("No paper candidates were found. This does not establish that no related research exists.")
    for warning in state.warnings:
        console.print(Text(f"Warning: {warning}", style="yellow"))
    for warning in state.relevance_warnings:
        console.print(Text(f"Review warning: {warning}", style="yellow"))
    if state.error_message:
        console.print(Text(state.error_message, style="red"))
    console.print("[dim]Relevance is a provisional local-model judgment from title/abstract evidence. Unassessed papers are not confirmed matches. API response rate is separate from relevance; full-text scientific validation has not been performed.[/dim]")


def render_analysis(console: Console, analyses: list[PaperAnalysis]) -> None:
    for result in analyses:
        labels = {"complete": "완료", "partial": "일부 확인", "unavailable": "분석 실패"}
        console.print(Text(f"{result.paper_id} · {labels[result.status]}", style="bold"))
        for finding in result.findings:
            if finding.kind == "result" and finding.status == "evidence_matched":
                pages = ", ".join(str(page) for page in dict.fromkeys(e.page for e in finding.evidence))
                console.print(Text(f"  {finding.claim} (PDF {pages}쪽)"))
        for warning in result.warnings:
            console.print(Text(warning, style="yellow"))


async def run_analyses(paths: list[Path], question: str, output_path: Path | None, console: Console) -> int:
    if output_path is not None and output_path.exists():
        console.print("Output file already exists. Choose a new path to preserve it.")
        return 2
    agent = AnalystAgent(Settings.from_env(), lambda event: console.print(Text(event.message)))
    results = []
    for path in paths:
        results.append(await agent.run(path, question=question))
    render_analysis(console, results)
    if output_path is not None:
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with output_path.open("x", encoding="utf-8") as handle:
                json.dump([result.model_dump(mode="json") for result in results], handle, ensure_ascii=False, indent=2)
                handle.write("\n")
        except OSError as exc:
            console.print(Text(f"결과를 저장하지 못했습니다 · {exc}", style="red"))
            return 1
    return int(any(result.status == "unavailable" for result in results))


def start_analysis(paths: list[Path], question: str, output_path: Path | None) -> int:
    return asyncio.run(run_analyses(paths, question, output_path, Console()))


async def run_cli(mock: bool = False, query: str | None = None, console: Console | None = None, *,
                  output_path: Path | None = None, paper_pdfs: dict[str, Path] | None = None) -> int:
    console = console or Console()
    if output_path is not None and output_path.exists():
        console.print("Output file already exists. Choose a new path to preserve it.")
        return 2
    mode = "DEMO" if mock else "LIVE"
    title = Text.assemble(
        ("RESEARCH HIPPO\n", "bold bright_magenta"),
        ("AI Research Assistant\n", "bold"),
        (f"MODE: {mode}", "yellow" if mock else "green"),
    )
    console.print(Panel(Align.center(title), border_style="bright_magenta"))
    if query is None:
        query = console.input("\n[bold]Enter Research Topic:[/bold]\n> ")
    if not query.strip():
        console.print("[bold red]Error:[/bold red] Research topic must not be empty.")
        return 2

    def on_event(event: AgentEvent) -> None:
        live_status.update(Text(f"🦛 {event.agent.title()}: {event.message}", style="bright_magenta"))
        console.print(Text(f"[{event.agent.upper()}] {event.status.value.upper()} — {event.message}"))

    orchestrator = None
    try:
        settings = Settings.from_env()
        client = create_llm_client(settings, mock=mock)
        orchestrator = ResearchOrchestrator(client, on_event, enable_search=not mock, settings=settings,
                                            paper_pdfs=paper_pdfs)
        with console.status("[bright_magenta]🦛 Planner is starting...[/bright_magenta]") as live_status:
            state = await orchestrator.run(query)
        assert state.research_plan is not None
        render_plan(console, state.research_plan, searched=state.search_performed)
        if state.search_performed:
            render_search(console, state)
        render_analysis(console, state.analysis_results)
        for line in critic_lines(state):
            console.print(Text(line))
        if output_path is not None:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with output_path.open("x", encoding="utf-8") as handle:
                handle.write(state.model_dump_json(indent=2))
            console.print(Text(f"Session saved: {output_path}"))
        analysis_failed = any(result.status == "unavailable" for result in state.analysis_results)
        return int(state.current_status is AgentStatus.ERROR or analysis_failed
                   or (paper_pdfs is not None and not state.analysis_results))
    except (LLMError, PlannerError, SearchError, OSError) as exc:
        console.print(Text(f"Error: {exc}", style="bold red"))
        if output_path is not None and orchestrator is not None and orchestrator.state is not None and not output_path.exists():
            try:
                output_path.parent.mkdir(parents=True, exist_ok=True)
                with output_path.open("x", encoding="utf-8") as handle:
                    handle.write(orchestrator.state.model_dump_json(indent=2))
                console.print(Text(f"Failed session saved: {output_path}"))
            except OSError as save_error:
                console.print(Text(f"Could not save failed session: {save_error}", style="red"))
        return 1


def start_cli(mock: bool = False, *, output_path: Path | None = None,
              paper_pdfs: dict[str, Path] | None = None) -> int:
    return asyncio.run(run_cli(mock=mock, output_path=output_path, paper_pdfs=paper_pdfs))
