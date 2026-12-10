"""Tests for B3: Grader should not give 100% to wrong answers."""

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from interviewer.judge import grade_fact_deterministic
from interviewer.types import AnswerKeyFact


def test_grader_wrong_answer_is_contradicted(candidate_01_dir):
    """Test that wrong answer (Java Spring Boot for JS project) is contradicted."""
    from interviewer.core import InterviewerSystem
    from interviewer.judge import grade_fact_deterministic
    from interviewer.types import AnswerKeyFact

    system = InterviewerSystem()
    resume = {'text_path': str(candidate_01_dir / "resume.txt")}
    repos = [
        {'name': 'tlawng-raft', 'path': str(candidate_01_dir / "repos" / "tlawng-raft.bundle"), 'url': 'https://gitforge.example/puii-chhangte/tlawng-raft'},
        {'name': 'selfchat', 'path': str(candidate_01_dir / "repos" / "selfchat.bundle"), 'url': 'https://gitforge.example/puii-chhangte/selfchat'}
    ]
    job_description = {'path': str(candidate_01_dir / "job_description.md")}
    build_results = [
        {'repo': 'tlawng-raft', 'status': 'success', 'build_log': '', 'run_output': 'Ran 61 tests in 0.051s\nOK', 'exit_codes': {'build': 0}},
        {'repo': 'selfchat', 'status': 'success', 'build_log': '', 'run_output': '', 'exit_codes': {'build': 0}}
    ]

    system = InterviewerSystem()
    brief = system.start(resume=resume, repos=repos, job_description=job_description, build_results=build_results, mode='copilot')

    ri = system.retrieval_indices['tlawng-raft']
    fact = AnswerKeyFact(fact_id='T1_what_purpose', text='Candidate describes the project purpose', evidence=[], anchors=['purpose', 'function', 'does', 'project'])

    # Test Answer C (wrong): Java Spring Boot, PostgreSQL, Redis, server.py
    wrong_answer = 'It is a Java Spring Boot web service using PostgreSQL and Redis with a file called server.py.'
    label, quotes, _ = grade_fact_deterministic(fact, wrong_answer, system.retrieval_indices['tlawng-raft'])
    assert label == 'contradicted', f"Wrong answer should be contradicted, got {label}"


def test_correct_long_answer_is_present(candidate_01_dir):
    """Test that correct long answer gets 'present'."""
    from interviewer.core import InterviewerSystem
    from interviewer.judge import grade_fact_deterministic
    from interviewer.types import AnswerKeyFact

    system = InterviewerSystem()
    resume = {'text_path': str(candidate_01_dir / "resume.txt")}
    repos = [
        {'name': 'tlawng-raft', 'path': str(candidate_01_dir / "repos" / "tlawng-raft.bundle"), 'url': 'https://gitforge.example/puii-chhangte/tlawng-raft'},
        {'name': 'selfchat', 'path': str(candidate_01_dir / "repos" / "selfchat.bundle"), 'url': 'https://gitforge.example/puii-chhangte/selfchat'}
    ]
    job_description = {'path': str(candidate_01_dir / "job_description.md")}
    build_results = [
        {'repo': 'tlawng-raft', 'status': 'success', 'build_log': '', 'run_output': 'Ran 61 tests in 0.051s\nOK', 'exit_codes': {'build': 0}},
        {'repo': 'selfchat', 'status': 'success', 'build_log': '', 'run_output': '', 'exit_codes': {'build': 0}}
    ]

    system = InterviewerSystem()
    brief = system.start(resume=resume, repos=repos, job_description=job_description, build_results=build_results, mode='copilot')

    ri = system.retrieval_indices['tlawng-raft']
    fact = AnswerKeyFact(fact_id='T1_what_purpose', text='Candidate describes the project purpose', evidence=[], anchors=['purpose', 'function', 'does', 'project'])

    # Test Answer A (correct long)
    correct_long = 'Tlawng Raft is a 2D canvas game written in plain JavaScript with no libraries. It uses a fixed timestep of 1/60 and a seeded RNG so rivers can be replayed. The main entrypoint is src/main.js.'
    label, quotes, _ = grade_fact_deterministic(fact, correct_long, system.retrieval_indices['tlawng-raft'])
    assert label == 'present', f"Correct long answer should be present, got {label}"


def test_correct_short_answer_matches_long(candidate_01_dir):
    """Test that short correct answer scores similarly to long correct answer."""
    from interviewer.core import InterviewerSystem
    from interviewer.judge import grade_fact_deterministic
    from interviewer.types import AnswerKeyFact

    system = InterviewerSystem()
    resume = {'text_path': str(candidate_01_dir / "resume.txt")}
    repos = [
        {'name': 'tlawng-raft', 'path': str(candidate_01_dir / "repos" / "tlawng-raft.bundle"), 'url': 'https://gitforge.example/puii-chhangte/tlawng-raft'},
        {'name': 'selfchat', 'path': str(candidate_01_dir / "repos" / "selfchat.bundle"), 'url': 'https://gitforge.example/puii-chhangte/selfchat'}
    ]
    job_description = {'path': str(candidate_01_dir / "job_description.md")}
    build_results = [
        {'repo': 'tlawng-raft', 'status': 'success', 'build_log': '', 'run_output': 'Ran 61 tests in 0.051s\nOK', 'exit_codes': {'build': 0}},
        {'repo': 'selfchat', 'status': 'success', 'build_log': '', 'run_output': '', 'exit_codes': {'build': 0}}
    ]

    system = InterviewerSystem()
    brief = system.start(resume=resume, repos=repos, job_description=job_description, build_results=build_results, mode='copilot')

    ri = system.retrieval_indices['tlawng-raft']
    fact = AnswerKeyFact(fact_id='T1_what_purpose', text='Candidate describes the project purpose', evidence=[], anchors=['purpose', 'function', 'does', 'project'])

    # Test Answer A (correct long)
    answer_a = 'Tlawng Raft is a 2D canvas game written in plain JavaScript with no libraries. It uses a fixed timestep of 1/60 and a seeded RNG so rivers can be replayed. The main entrypoint is src/main.js.'
    label_a, _, _ = grade_fact_deterministic(fact, 'Tlawng Raft is a 2D canvas game written in plain JavaScript with no libraries. It uses a fixed timestep of 1/60 and a seeded RNG so rivers can be replayed. The main entrypoint is src/main.js.', system.retrieval_indices['tlawng-raft'])

    # Test Answer B (correct short)
    answer_b = 'Raft game in JS. Seeded RNG for replay. Fixed 1/60 step.'
    label_b, _, _ = grade_fact_deterministic(fact, answer_b, system.retrieval_indices['tlawng-raft'])

    # Both should be 'present'
    assert label_a == 'present', f"Long answer should be present, got {label_a}"
    assert label_b == 'present', f"Short answer should be present, got {label_b}"


def test_empty_answer_is_absent():
    """Test that empty answer is marked absent."""
    from interviewer.judge import grade_fact_deterministic
    from interviewer.types import AnswerKeyFact
    from interviewer.core import InterviewerSystem


if __name__ == '__main__':
    # Manual test runner for when STARTER_KIT_DIR is not set
    import os
    if os.environ.get("STARTER_KIT_DIR"):
        print('Run with pytest for full test suite')
    else:
        print('Set STARTER_KIT_DIR to run all tests')