import sys
sys.path.insert(0, r'D:\Downloads\ai-interviewer')

from interviewer.core import InterviewerSystem
from interviewer.judge import grade_fact_deterministic
from interviewer.types import AnswerKeyFact

system = InterviewerSystem()
resume = {'text_path': r'D:\Downloads\iicpc\candidates\candidate_01\resume.txt'}
repos = [
    {'name': 'tlawng-raft', 'path': r'D:\Downloads\iicpc\candidates\candidate_01\repos\tlawng-raft.bundle', 'url': 'https://gitforge.example/puii-chhangte/tlawng-raft'},
    {'name': 'selfchat', 'path': r'D:\Downloads\iicpc\candidates\candidate_01\repos\selfchat.bundle', 'url': 'https://gitforge.example/puii-chhangte/selfchat'}
]
job_description = {'path': r'D:\Downloads\iicpc\candidates\candidate_01\job_description.md'}
build_results = [
    {'repo': 'tlawng-raft', 'status': 'success', 'build_log': '', 'run_output': 'Ran 61 tests in 0.051s\nOK', 'exit_codes': {'build': 0}},
    {'repo': 'selfchat', 'status': 'success', 'build_log': '', 'run_output': '', 'exit_codes': {'build': 0}}
]

system = InterviewerSystem()
brief = system.start(resume={'text_path': r'D:\Downloads\iicpc\candidates\candidate_01\resume.txt'}, repos=repos, job_description=job_description, build_results=build_results, mode='copilot')

# Test vague answers
vague_answers = [
    'It is a project that does useful things and I learned a lot while building it, it was a great experience and the design is clean and scalable.',
    'It is well structured, handles many cases and is robust, with a clear flow and good modules.'
]

from interviewer.judge import grade_fact_deterministic
from interviewer.types import AnswerKeyFact

for i, answer in enumerate(vague_answers):
    plan = system.plan[i]
    fact = system.plan[i].answer_key[0]
    ri = system.retrieval_indices['tlawng-raft']
    label, quotes = grade_fact_deterministic(fact, answer, system.retrieval_indices['tlawng-raft'])
    print(f'Answer {i+1}: {label}')

print('Done')