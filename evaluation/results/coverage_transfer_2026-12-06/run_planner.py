import asyncio, json, time
from dataclasses import asdict, replace
from pathlib import Path
from agents.planner import PlannerAgent
from config.settings import Settings
from core.state import ResearchState
from llm.client import OllamaLLMClient
from llm.search import OllamaSearchQueryGenerator

root = Path(__file__).parent
old = Path('evaluation/results/planner_first_gate_2026-12-01/score.json')
before = json.loads(old.read_text())
development = [{'id':r['case_id'],'query':r['topic']} for r in before['runs']]
novel = json.loads((root/'new_planner_gold.json').read_text())
settings = replace(Settings.from_env(), llm_provider='ollama', llm_model='qwen3:8b', llm_timeout=180)

async def run():
    with (root/'planner_runs.jsonl').open('x') as out:
        for split, cases in [('development',development),('new_topics',novel)]:
            for case in cases:
                variants = ['after'] if split == 'development' else ['before','after']
                for variant in variants:
                    start = time.monotonic()
                    client = OllamaLLMClient(settings)
                    prompt = root/'planner_before.md' if variant == 'before' else root/'planner_after.md'
                    agent = PlannerAgent(client, prompt_path=prompt)
                    gen = OllamaSearchQueryGenerator(settings)
                    plan = queries = None
                    error = None
                    try:
                        plan = await agent.run(case['query'],ResearchState(user_query=case['query']))
                        queries = await gen.generate(plan)
                    except Exception as exc:
                        error = str(exc)
                    row = dict(split=split, id=case['id'], variant=variant,
                               plan=plan.model_dump() if plan else None,
                               queries=queries.model_dump() if queries else None, error=error,
                               planner_call=asdict(client.last_call) if client.last_call else None,
                               query_calls=[asdict(c) for c in gen.call_history],
                               seconds=round(time.monotonic()-start,2))
                    out.write(json.dumps(row,ensure_ascii=False)+'\n');out.flush()
                    print(split,case['id'],variant,row['seconds'],error or 'ok',flush=True)
asyncio.run(run())
