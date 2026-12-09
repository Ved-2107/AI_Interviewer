"""Tests for B1: Test count reading from build.log in addition to run_output."""

import sys
import tempfile
import os
sys.path.insert(0, r'D:\Downloads\ai-interviewer')

from interviewer.verify import verify_counted_claim
from interviewer.repo.buildinfo import parse_build_info
from interviewer.types import ClaimStatus


def test_verify_counted_claim_from_run_output():
    """Test that test count is read from run_output.txt."""
    # Create a mock build_info with run_output
    build_result = {
        'repo': 'selfchat', 
        'status': 'success', 
        'build_log': '', 
        'run_output': 'Ran 61 tests in 0.051s\nOK', 
        'exit_codes': {'build': 0}
    }
    bi = parse_build_info(build_result)
    
    # Create a mock git_facts
    class MockGitFacts:
        def __init__(self):
            self.repo_name = 'selfchat'
            self.test_counts = {'test_functions': 61, 'test_files': 5}
            self.commit_count = 10
            self.head_commit = 'a' * 40
    
    gf = MockGitFacts()
    cm = None  # Not needed for run_output test
    ri = None
    
    # Test claim matching run_output
    claim = 'Wrote 61 unittest tests'
    result = verify_counted_claim(claim, gf, None, bi)
    assert result[0].value == 'verified', f"Expected verified, got {result[0].value}"
    assert 'run output' in result[2], f"Expected 'run output' in details, got: {result[2]}"


def test_verify_counted_claim_from_build_log():
    """Test that test count is read from build.log when run_output is empty."""
    # Use the build.log from candidate_03's parcel-tracker build_results
    build_log_path = r'D:\Downloads\iicpc\candidates\candidate_03\build_results\parcel-tracker\build.log'
    with open(build_log_path, 'r') as f:
        build_log_content = f.read()
    
    gf = type('MockGitFacts', (), {
        'repo_name': 'parcel-tracker',
        'test_counts': {'test_functions': 68, 'test_files': 5},
        'commit_count': 31,
        'head_commit': 'a' * 40
    })()
    
    cm = None
    ri = None
    
    build_result = {
        'repo': 'parcel-tracker', 
        'status': 'success', 
        'build_log': build_log_content, 
        'run_output': '', 
        'exit_codes': {'build': 0}
    }
    bi = parse_build_info(build_result)
    
    # Test claim matching build_log
    claim = 'Wrote 68 unittest tests, including API tests that run against a live server on a free port. Found and fixed a bug where two events in the same second gave a wrong status.'
    result = verify_counted_claim(claim, gf, None, bi)
    assert result[0].value == 'verified', f"Expected verified, got {result[0].value}: {result[2]}"
    assert 'build log' in result[2], f"Expected 'build log' in details, got: {result[2]}"


def test_verify_counted_claim_roomsplit():
    """Test roomsplit 26 tests claim from build.log."""
    build_log_path = r'D:\Downloads\iicpc\candidates\candidate_03\build_results\roomsplit\build.log'
    with open(build_log_path, 'r') as f:
        build_log_content = f.read()
    
    class MockGitFacts:
        def __init__(self):
            self.repo_name = 'roomsplit'
            self.test_counts = {'test_functions': 26, 'test_files': 10}
            self.commit_count = 8
            self.head_commit = 'b' * 40
    
    gf = MockGitFacts()
    
    build_result = {'repo': 'roomsplit', 'status': 'success', 'build_log': open(r'D:\Downloads\iicpc\candidates\candidate_03\build_results\roomsplit\build.log', 'r').read(), 'run_output': '', 'exit_codes': {'build': 0}}
    bi = parse_build_info(build_result)
    
    claim = 'The settle command pairs the people who owe with the people who are owed in name order, so the list of payments stays the same from week to week. Covered by 26 unit tests, some with random data.'
    result = verify_counted_claim(claim, gf, None, bi)
    assert result[0].value == 'verified', f"Expected verified, got {result[0].value}: {result[2]}"
    assert 'build log' in result[2], f"Expected 'build log' in details, got: {result[2]}"


def test_verify_counted_claim_logtally():
    """Test logtally 8 unit tests claim from build.log."""
    build_log_path = r'D:\Downloads\iicpc\candidates\candidate_04\build_results\logtally\build.log'
    with open(build_log_path, 'r') as f:
        build_log_content = f.read()
    
    class MockGitFacts:
        def __init__(self):
            self.repo_name = 'logtally'
            self.test_counts = {'test_functions': 8, 'test_files': 4}
            self.commit_count = 6
            self.head_commit = 'c' * 40
    
    gf = MockGitFacts()
    
    build_result = {'repo': 'logtally', 'status': 'success', 'build_log': open(r'D:\Downloads\iicpc\candidates\candidate_04\build_results\logtally\build.log', 'r').read(), 'run_output': '', 'exit_codes': {'build': 0}}
    bi = parse_build_info(build_result)
    
    claim = '8 unit tests written with unittest.'
    result = verify_counted_claim(claim, gf, None, bi)
    assert result[0].value == 'verified', f"Expected verified, got {result[0].value}: {result[2]}"
    assert 'build log' in result[2], f"Expected 'build log' in details, got: {result[2]}"


def test_contradicted_claim_without_evidence_is_unverifiable():
    """Test that a contradicted claim with no evidence becomes unverifiable."""
    from interviewer.verify import verify_counted_claim
    from interviewer.types import ClaimStatus
    
    # Create a mock git_facts with no test count evidence
    class MockGitFacts:
        def __init__(self):
            self.repo_name = 'test'
            self.test_counts = {'test_functions': 0, 'test_files': 0}
            self.commit_count = 10
            self.head_commit = 'a' * 40
    
    gf = MockGitFacts()
    
    # Claim disagrees with code count (0) but no run_output/build_log
    build_result = {'repo': 'test', 'status': 'success', 'build_log': '', 'run_output': '', 'exit_codes': {'build': 0}}
    bi = parse_build_info(build_result)
    
    claim = 'Wrote 100 unittest tests'
    result = verify_counted_claim(claim, gf, None, bi)
    # Should be UNVERIFIABLE, not CONTRADICTED, because no evidence
    assert result[0] == ClaimStatus.UNVERIFIABLE, f"Expected UNVERIFIABLE, got {result[0].value}: {result[2]}"


if __name__ == '__main__':
    test_verify_counted_claim_from_run_output()
    test_verify_counted_claim_from_build_log()
    test_verify_counted_claim_roomsplit()
    test_verify_counted_claim_logtally()
    test_contradicted_claim_without_evidence_is_unverifiable()
    print('All B1 tests passed!')