import asyncio,json
from pathlib import Path
from dataclasses import replace
from agents.search import SearchAgent, SearchError
from agents.analyst import AnalystAgent
from agents.critic import CriticAgent
from schemas.critic import CriticCase
from schemas.research import ResearchTask
from config.settings import Settings
from llm.search_relevance import OllamaRelevanceAssessor
from llm.search_ranking import OllamaEvidenceRanker
from evaluation.critic_pilot import score
from tools.providers import default_providers

root=Path(__file__).parent
ref=json.loads((root/'asr_reference.json').read_text())
settings=replace(Settings.from_env(),llm_provider='ollama',llm_model='qwen3:8b',llm_timeout=180)
pdf=root/'asr-wav2vec-switch.pdf'
def save(name,obj):
    (root/name).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+'\n')
async def search():
    agent=SearchAgent(default_providers(),relevance_assessor=OllamaRelevanceAssessor(settings),
                      ranker=OllamaEvidenceRanker(settings),candidate_limit=4)
    task=ResearchTask(id='asr-noise',title='Noise robustness of speech recognition',
                      objective='Which methods or benchmarks measure ASR word error rate under real or simulated background noise?')
    try:
        row=await agent.run(task,research_query=ref['topic'],queries=[ref['search_query']])
    except SearchError as exc:
        if exc.result is None:
            raise
        row=exc.result
    save('asr_search.json',row.model_dump(mode='json'))
    print('Search',row.status,len(row.papers),flush=True)
async def analyze_and_critic():
    results=[]
    for raw in ref['critic_cases']:
        case=CriticCase.model_validate(raw)
        result=await CriticAgent(settings).run(case,{ref['analysis_paper']:pdf})
        results.append(result)
        save(case.case_id+'.json',result.model_dump(mode='json'))
        print(case.case_id,[(v.error_type,v.action) for v in result.verdicts],flush=True)
    save('asr_critic_score.json',score(results,ref['critic_gold']))
    result=await AnalystAgent(settings).run(pdf,paper_id=ref['analysis_paper'],question=ref['topic'])
    save('asr_analysis.json',result.model_dump(mode='json'))
    print('Analysis',result.status,len(result.findings),flush=True)
async def main():
    for item in await asyncio.gather(search(),analyze_and_critic(),return_exceptions=True):
        if isinstance(item,BaseException):
            print(type(item).__name__,str(item),flush=True)
asyncio.run(main())
