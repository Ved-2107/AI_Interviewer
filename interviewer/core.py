"""InterviewerSystem: Main class implementing the 7 methods."""

from __future__ import annotations
import json
import os
import tempfile
import subprocess
from pathlib import Path
from typing import Dict, List, Any, Optional
from interviewer.types import (
    Brief, Suggestion, Assessment, Notes, Report, Ranking,
    StartParams, InterviewMode, Area, TurnRecord, Verdict,
)
from interviewer.evidence import (
    make_code_evidence, make_commit_evidence, make_build_evidence,
    make_answer_evidence, make_resume_evidence, make_job_description_evidence,
    validate_brief, validate_report,
)
from interviewer.resume import parse_resume, match_projects_to_repos
from interviewer.jd import parse_job_description
from interviewer.repo import (
    extract_git_facts, build_code_map, build_retrieval_index,
    parse_build_info, BuildInfo, GitFacts, CodeMap, RetrievalIndex,
)
from interviewer.verify import verify_claim, rank_projects_by_relevance
from interviewer.plan import create_interview_plan, PlanContext, QuestionPlan
from interviewer.questions import instantiate_question
from interviewer.judge import grade_answer
from interviewer.notes import NotesStore
from interviewer.verdict import (
    compute_skill_level, compute_project_verdict, compute_overall_verdict,
    compute_job_fit, generate_summary, assemble_report, HeuristicsRegistry,
)
from interviewer.rank import rank_candidates
from interviewer.trust import sanitize_injection, create_claims_only_view
from interviewer.metrics import get_metrics


class InterviewerSystem:
    """Main interviewer system implementing the 7 methods."""
    
    def __init__(self):
        self.mode: Optional[InterviewMode] = None
        self.projects: List[Dict] = []
        self.plan: List[QuestionPlan] = []
        self.turn_records: List[TurnRecord] = []
        self.notes_store = NotesStore()
        self.heuristics = HeuristicsRegistry()
        
        # Repo data
        self.git_facts_map: Dict[str, GitFacts] = {}
        self.code_maps: Dict[str, CodeMap] = {}
        self.retrieval_indices: Dict[str, RetrievalIndex] = {}
        self.build_infos: Dict[str, BuildInfo] = {}
        self.build_results: List[Dict] = []
        
        # JD data
        self.jd_requirements: List[str] = []
        self.jd_must_have: List[str] = []
        self.jd_nice_to_have: List[str] = []
        
        # State
        self.current_turn = 0
        self.current_question = ""
        self.current_suggested_question = ""
        self.current_area = ""
        self.current_project = ""
        self.candidate_name = ""
        self.candidate_email = ""
        self.identity_resolved: Dict[str, bool] = {}
        
        # Clarification tracking (R8-1)
        self.pending_clarification: Optional[str] = None
        self.clarification_for_turn: int = 0
        self.clarification_asked: bool = False
        
        # Temp directory for git bundles
        self.temp_dir = None
    
    def start(
        self,
        resume: Dict[str, str],
        repos: List[Dict[str, str]],
        job_description: Dict[str, str],
        build_results: List[Dict[str, Any]],
        mode: str,
    ) -> Brief:
        """Initialize interview with candidate data."""
        metrics = get_metrics()
        with metrics.time_method("start"):
            self.mode = InterviewMode(mode)
            self.build_results = build_results
            
            # Parse resume
            resume_text = self._read_file(resume["text_path"])
            parsed_resume = parse_resume(resume_text)
            self.candidate_name = self._extract_name(resume_text)
            self.candidate_email = self._extract_email(resume_text)
            
            # Parse job description
            jd_text = self._read_file(job_description["path"])
            parsed_jd = parse_job_description(jd_text)
            self.jd_requirements = parsed_jd.requirements
            self.jd_must_have = parsed_jd.must_have
            self.jd_nice_to_have = parsed_jd.nice_to_have
            
            # Extract repo paths (bundles need to be cloned)
            repo_paths = self._prepare_repos(repos)
            
            # Match projects to repos
            project_repo_map = match_projects_to_repos(parsed_resume.projects, repos)
            
            # Analyze each repository
            for repo in repos:
                repo_name = repo["name"]
                repo_path = repo_paths.get(repo_name)
                if repo_path:
                    self._analyze_repo(repo_name, repo_path)
            
            # Build projects list with verification
            self.projects = []
            for project in parsed_resume.projects:
                repo_name = project_repo_map.get(project["name"])
                build_status = "unknown"
                if repo_name:
                    build_result = next((b for b in build_results if b["repo"] == repo_name), None)
                    if build_result:
                        build_status = build_result["status"]
                
                # Verify claims
                claims = []
                for claim_text in project.get("claims", []):
                    result = verify_claim(
                        claim=claim_text,
                        project_name=project["name"],
                        repo_name=repo_name,
                        git_facts=self.git_facts_map.get(repo_name) if repo_name else None,
                        code_map=self.code_maps.get(repo_name) if repo_name else None,
                        retrieval_index=self.retrieval_indices.get(repo_name) if repo_name else None,
                        build_info=self.build_infos.get(repo_name) if repo_name else None,
                        candidate_name=self.candidate_name,
                        candidate_email=self.candidate_email,
                    )
                    claims.append({
                        "claim": claim_text,
                        "status": result.status,
                        "evidence": result.evidence,
                    })
                    
                    # Record heuristic for claim verification
                    status_str = "claim_verified" if result.status == "verified" else result.status
                    verdict_str = "verified" if result.status == "verified" else ("contradicted" if result.status == "contradicted" else "unverifiable")
                    self.heuristics.record("H5_test_count_tolerance", status_str, 0.20, verdict_str)
                    
                    # Update notes - use the already-matched repo_name from project_repo_map
                    head_commit = self.git_facts_map.get(repo_name, {}).head_commit if repo_name in self.git_facts_map else ""
                    self.notes_store.update_from_claim_verification(
                        project["name"], claim_text, result.status.value, result.evidence, resume_text, repo_name, head_commit
                    )
                
                # Build statements from verified facts
                statements = self._build_statements(project, repo_name, claims)
                
                self.projects.append({
                    "name": project["name"],
                    "repo": repo_name,
                    "overview": self._generate_overview(project, repo_name),
                    "relevance": self._generate_relevance(project, repo_name),
                    "build_status": build_status,
                    "claims": claims,
                    "statements": statements,
                })
            
            # Rank projects by relevance
            self.projects = rank_projects_by_relevance(
                self.projects,
                self.jd_requirements,
                self.git_facts_map,
                self.code_maps,
                self.retrieval_indices,
            )
            
            # Create interview plan
            ctx = PlanContext(
                projects=self.projects,
                jd=parsed_jd,
                git_facts_map=self.git_facts_map,
                code_maps=self.code_maps,
                retrieval_indices=self.retrieval_indices,
                build_infos=self.build_infos,
                identity_resolved=self.identity_resolved,
                candidate_name=self.candidate_name,
            )
            self.plan = create_interview_plan(ctx)
            
            # Record heuristics
            for project in self.projects:
                repo_name = project.get("repo")
                if repo_name and repo_name in self.git_facts_map:
                    gf = self.git_facts_map[repo_name]
                    self.heuristics.record("H1_bulk_history", gf.largest_commit_share, 0.80, 
                        "bulk_history" if gf.largest_commit_share >= 0.80 and gf.commit_count <= 3 else "normal")
                    if self.candidate_name and repo_name in self.identity_resolved:
                        resolved = self.identity_resolved[repo_name]
                        self.heuristics.record("H3_identity_resolution", 
                            1.0 if resolved else 0.0, 0.5,
                            "resolved" if resolved else "unresolved")
                        # Record in notes with valid commit hash
                        details = "resolved via git author matching" if resolved else "could not match to git authors"
                        gf = self.git_facts_map.get(repo_name)
                        head_commit = gf.head_commit if gf and gf.head_commit and len(gf.head_commit) >= 7 else "0" * 40
                        self.notes_store.update_identity(project["name"], resolved, details, "", repo_name, head_commit)
            
            # Generate brief
            brief = self._generate_brief()
            
            # Validate brief
            errors = validate_brief(brief)
            if errors:
                print(f"WARNING: Brief validation errors: {errors}", flush=True)
            
            return brief
    
    def _prepare_repos(self, repos: List[Dict]) -> Dict[str, str]:
        """Clone git bundles to temp directory."""
        if self.temp_dir is None:
            self.temp_dir = tempfile.mkdtemp(prefix="interviewer_repos_")
        
        repo_paths = {}
        for repo in repos:
            bundle_path = repo.get("path") or repo.get("bundle")
            if bundle_path and os.path.exists(bundle_path):
                clone_path = os.path.join(self.temp_dir, repo["name"])
                subprocess.run(
                    ["git", "clone", bundle_path, clone_path],
                    capture_output=True, check=True
                )
                # Ensure main branch
                subprocess.run(
                    ["git", "-C", clone_path, "checkout", "main"],
                    capture_output=True
                )
                repo_paths[repo["name"]] = clone_path
        
        return repo_paths
    
    def _analyze_repo(self, repo_name: str, repo_path: str):
        """Extract all repo analysis data."""
        # Git facts
        gf = extract_git_facts(repo_path, repo_name, self.candidate_name, self.candidate_email)
        self.git_facts_map[repo_name] = gf
        
        # Identity resolution
        self.identity_resolved[repo_name] = self._resolve_identity(gf)
        
        # Code map
        cm = build_code_map(repo_path, repo_name)
        self.code_maps[repo_name] = cm
        
        # Retrieval index
        ri = build_retrieval_index(cm)
        self.retrieval_indices[repo_name] = ri
        
        # Build info
        build_result = next((b for b in self.build_results if b["repo"] == repo_name), None)
        if build_result:
            bi = parse_build_info(build_result)
            self.build_infos[repo_name] = bi
    
    def _resolve_identity(self, gf: GitFacts) -> bool:
        """Resolve candidate identity to git authors (D11)."""
        if not self.candidate_name:
            return False
        
        # Extract handle from resume URLs
        handle = None
        # This would need the repo URL - simplified for now
        
        # Check for exact match or single author
        if len(gf.authors) == 1:
            author = list(gf.authors.values())[0]
            # Simple name overlap check
            candidate_tokens = set(self.candidate_name.lower().split())
            author_tokens = set(author["name"].lower().split())
            overlap = len(candidate_tokens & author_tokens) / max(len(candidate_tokens), 1)
            return overlap >= 0.5
        
        # Check for handle match in authors
        if handle:
            for author_info in gf.authors.values():
                if handle.lower() in author_info["name"].lower() or handle.lower() in author_info["email"].lower():
                    return True
        
        return False
    
    def _read_file(self, path: str) -> str:
        with open(path, 'r', encoding='utf-8', errors='replace') as f:
            return f.read()
    
    def _extract_name(self, resume_text: str) -> str:
        # First non-empty line that looks like a name
        for line in resume_text.split('\n'):
            line = line.strip()
            if line and not line.startswith(('-', '*', '•', '#', 'http')):
                # Check if it's a name (2-3 capitalized words)
                parts = line.split()
                if 2 <= len(parts) <= 3 and all(p[0].isupper() for p in parts if p):
                    return line
        return ""
    
    def _extract_email(self, resume_text: str) -> str:
        import re
        match = re.search(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', resume_text)
        return match.group(0) if match else ""
    
    def _generate_overview(self, project: Dict, repo_name: Optional[str]) -> str:
        if not repo_name or repo_name not in self.git_facts_map:
            return f"{project['name']}: No repository linked."
        
        gf = self.git_facts_map[repo_name]
        cm = self.code_maps.get(repo_name)
        lang = "unknown"
        if cm:
            exts = set()
            for f in cm.file_tree.keys():
                if '.' in f:
                    exts.add(f.split('.')[-1])
            lang = ", ".join(sorted(exts)) if exts else "unknown"
        
        return f"{project['name']}: {gf.commit_count} commits, {len(cm.file_tree) if cm else 0} files ({lang}). Main entrypoints: {', '.join(gf.entrypoints[:3]) if gf.entrypoints else 'none'}."
    
    def _generate_relevance(self, project: Dict, repo_name: Optional[str]) -> str:
        if not repo_name:
            return "No repository to assess relevance."
        
        # Check overlap with JD requirements
        project_claims = " ".join(project.get("claims", [])).lower()
        matches = sum(1 for req in self.jd_requirements if any(w in project_claims for w in req.lower().split()[:5]))
        
        if matches >= 3:
            return f"High relevance: matches {matches} job requirements."
        elif matches >= 1:
            return f"Moderate relevance: matches {matches} job requirements."
        else:
            return "Low relevance: minimal keyword overlap with job requirements."
    
    def _build_statements(self, project: Dict, repo_name: Optional[str], claims: List[Dict]) -> List[Dict]:
        statements = []
        
        if repo_name and repo_name in self.git_facts_map:
            gf = self.git_facts_map[repo_name]
            head_commit = gf.head_commit if len(gf.head_commit) >= 7 else None
            
            # Commit count statement
            evidence = [make_commit_evidence(repo_name, head_commit)] if head_commit else []
            statements.append({
                "text": f"Repository has {gf.commit_count} commits on main.",
                "evidence": evidence,
            })
            
            # Author count
            statements.append({
                "text": f"Repository has {len(gf.authors)} author(s).",
                "evidence": evidence,
            })
            
            # Test counts
            if gf.test_counts.get("test_functions", 0) > 0:
                statements.append({
                    "text": f"Repository has {gf.test_counts['test_functions']} test functions in {gf.test_counts['test_files']} test files.",
                    "evidence": evidence,
                })
        
        # Verified claims as statements
        for claim in claims:
            if claim["status"] == "verified":
                statements.append({
                    "text": f"Verified: {claim['claim']}",
                    "evidence": claim["evidence"],
                })
        
        return statements
    
    def _generate_brief(self) -> Brief:
        summary = f"Candidate {self.candidate_name or 'Unknown'} claims {len(self.projects)} project(s). "
        summary += f"Interview mode: {self.mode.value}. "
        
        repo_count = sum(1 for p in self.projects if p["repo"])
        summary += f"{repo_count} project(s) have linked repositories. "
        
        if self.identity_resolved:
            resolved_count = sum(1 for v in self.identity_resolved.values() if v)
            summary += f"Identity resolved for {resolved_count}/{len(self.identity_resolved)} repo(s). "
        
        # Plan summary
        from interviewer.plan import cap_focus
        plan_summary = []
        for plan_item in self.plan:
            plan_summary.append(f"{plan_item.area}: {cap_focus(plan_item.focus, 60)}")
        summary += "Plan: " + "; ".join(plan_summary[:5]) + ("..." if len(plan_summary) > 5 else "")
        
        return {
            "summary": summary,
            "projects": self.projects,
            "plan": [{"area": p.area, "focus": p.focus} for p in self.plan],
        }
    
    def suggest(self) -> Suggestion:
        """Suggest next question."""
        metrics = get_metrics()
        with metrics.time_method("suggest"):
            self.current_turn = len(self.turn_records) + 1
            
            if self.current_turn > 10:
                return {
                    "question": None,
                    "reason": "Question limit of 10 reached.",
                    "area": None,
                    "project": None,
                    "evidence": [],
                }
            
            # AI-only stop rule (H10)
            if self.mode == InterviewMode.AI_ONLY:
                if self._should_stop_ai_only():
                    return {
                        "question": None,
                        "reason": "All areas covered or max attempts reached.",
                        "area": None,
                        "project": None,
                        "evidence": [],
                    }
            
            # R8-1: Check for pending clarification question
            if self.pending_clarification and not self.clarification_asked:
                self.clarification_asked = True
                self.clarification_for_turn = self.current_turn
                return {
                    "question": self.pending_clarification,
                    "reason": "Clarification requested after contradiction",
                    "area": self.current_area,
                    "project": self.current_project,
                    "evidence": [],
                }
            
            # AI-only stop rule (H10)
            if self.mode == InterviewMode.AI_ONLY:
                if self._should_stop_ai_only():
                    return {
                        "question": None,
                        "reason": "All areas covered or max attempts reached.",
                        "area": None,
                        "project": None,
                        "evidence": [],
                    }
            
            # Get next planned question
            if self.current_turn <= len(self.plan):
                plan_item = self.plan[self.current_turn - 1]
                question, answer_key = instantiate_question(plan_item)
                
                self.current_suggested_question = question
                self.current_area = plan_item.area
                self.current_project = plan_item.project
                
                # Store answer key for grading
                plan_item.answer_key = answer_key
                
                return {
                    "question": question,
                    "reason": plan_item.focus,
                    "area": plan_item.area,
                    "project": plan_item.project,
                    "evidence": [],
                }
            
            return {
                "question": None,
                "reason": "No more planned questions.",
                "area": None,
                "project": None,
                "evidence": [],
            }
    
    def _should_stop_ai_only(self) -> bool:
        """Check AI-only stop rule (H10)."""
        # Check if all 4 areas have level evidence
        areas_covered = set()
        for t in self.turn_records:
            if t.coverage_ratio >= 0.6:
                areas_covered.add(t.area)
        
        if len(areas_covered) >= 4:
            return True
        
        # Check if ownership state unchanged for 2 consecutive turns
        if len(self.turn_records) >= 2:
            last_two = self.turn_records[-2:]
            if all(t.area == "ownership" and t.coverage_ratio < 0.3 for t in last_two):
                return True
        
        return False
    
    def asked(self, question: str) -> Dict:
        """Record the question actually asked."""
        self.current_question = question
        # R8-1: Track when clarification question is asked
        if self.pending_clarification and question == self.pending_clarification:
            self.clarification_asked = True
        return {}
    
    def record(self, candidate_answer: str) -> Assessment:
        """Grade the candidate's answer."""
        metrics = get_metrics()
        with metrics.time_method("record"):
            turn = self.current_turn
            
            # Find the plan item for this turn
            plan_item = self.plan[self.current_turn - 1] if self.current_turn <= len(self.plan) else None
            
            if plan_item and hasattr(plan_item, 'answer_key'):
                answer_key = plan_item.answer_key
            else:
                answer_key = []
            
            # Get retrieval index for grounding check
            repo_name = None
            for p in self.projects:
                if p["name"] == self.current_project:
                    repo_name = p.get("repo")
                    break
            retrieval_index = self.retrieval_indices.get(repo_name) if repo_name else None
            
            # Grade answer
            grade = grade_answer(
                turn=turn,
                question=self.current_question,
                answer=candidate_answer,
                answer_key=answer_key,
                retrieval_index=retrieval_index,
                use_llm=True,
            )
            
            # Create turn record
            turn_record = TurnRecord(
                turn=turn,
                question=self.current_question,
                answer=candidate_answer,
                suggested_question=self.current_suggested_question,
                area=self.current_area,
                project=self.current_project,
                judgments=grade.judgments,
                coverage_ratio=grade.coverage_ratio,
                contradictions=grade.contradictions,
                grounded_tokens=grade.grounded_tokens,
                follow_up=grade.follow_up,
                assessment=grade.assessment,
                evidence=grade.evidence,
            )
            
            # Add JD requirement IDs if available
            if plan_item:
                turn_record.jd_requirement_ids = plan_item.jd_requirement_ids
                turn_record.target_level = plan_item.target_level
            
            self.turn_records.append(turn_record)
            
            # Update notes
            self.notes_store.update_from_turn(turn_record, self.current_project)
            
            # Record heuristics
            self.heuristics.record("H6_coverage_pass", grade.coverage_ratio, 0.60,
                "pass" if grade.coverage_ratio >= 0.60 else ("partial" if grade.coverage_ratio >= 0.30 else "fail"))
            self.heuristics.record("H8_vagueness", grade.grounded_tokens, 0,
                "vague" if grade.grounded_tokens == 0 else "grounded")
            
            # R8-1: Set pending clarification if contradiction detected
            # Check if this turn has a contradiction that wasn't in previous turn
            has_new_contradiction = False
            if self.turn_records:
                prev_contradictions = set()
                if len(self.turn_records) >= 2:
                    for j in self.turn_records[-2].judgments:
                        if j.label == "contradicted":
                            prev_contradictions.add(j.fact_id)
                
                for j in grade.judgments:
                    if j.label == "contradicted" and j.fact_id not in prev_contradictions:
                        has_new_contradiction = True
                        break
            
            if has_new_contradiction and grade.follow_up:
                self.pending_clarification = grade.follow_up
                self.clarification_asked = False
                self.clarification_for_turn = self.current_turn
            
            return {
                "assessment": grade.assessment,
                "follow_up": grade.follow_up,
                "evidence": grade.evidence,
            }
    
    def notes(self) -> Notes:
        """Return live notes."""
        metrics = get_metrics()
        with metrics.time_method("notes"):
            return self.notes_store.get_notes()
    
    def report(self) -> Report:
        """Generate final report."""
        metrics = get_metrics()
        with metrics.time_method("report"):
            # Compute project verdicts
            project_verdicts = []
            for project in self.projects:
                repo_name = project.get("repo")
                pv = compute_project_verdict(
                    project_name=project["name"],
                    repo_name=repo_name,
                    turn_records=self.turn_records,
                    notes=self.notes_store,
                    git_facts=self.git_facts_map.get(repo_name) if repo_name else None,
                    identity_resolved=self.identity_resolved.get(repo_name, False) if repo_name else False,
                    authorship_share=0.0,  # Would need to compute from git_facts
                )
                project_verdicts.append(pv)
            
            # Compute overall verdict
            overall_verdict, verdict_evidence = compute_overall_verdict(project_verdicts, self.projects)
            
            # Compute skills (aggregate across projects)
            skills = {}
            for area in ("ownership", "understanding", "design_reasoning"):
                # Aggregate across all projects
                all_turns = [t for t in self.turn_records if t.area == area]
                if all_turns:
                    # Use best project's level for this area
                    best_level = 0
                    best_evidence = []
                    for project in self.projects:
                        skill = compute_skill_level(Area(area), self.turn_records, project["name"], self.notes_store)
                        if skill["level"] and skill["level"] > best_level:
                            best_level = skill["level"]
                            best_evidence = skill["evidence"]
                    skills[area] = {"level": best_level if best_level > 0 else None, "evidence": best_evidence}
                else:
                    skills[area] = {"level": None, "evidence": []}
            
            # Compute job fit
            job_fit = compute_job_fit(self.jd_requirements, self.turn_records, project_verdicts)
            
            # Generate summary
            summary = generate_summary(overall_verdict, project_verdicts, skills, job_fit)
            
            # Assemble report
            report = assemble_report(
                overall_verdict=overall_verdict,
                verdict_evidence=verdict_evidence,
                summary=summary,
                project_verdicts=project_verdicts,
                skills=skills,
                job_fit=job_fit,
                heuristics=self.heuristics.to_heuristics_list(),
            )
            
            # Validate report
            errors = validate_report(report)
            if errors:
                print(f"WARNING: Report validation errors: {errors}", flush=True)
            
            return report
    
    def rank(self, job_description: Dict[str, str], reports: List[Dict]) -> Ranking:
        """Rank candidates."""
        metrics = get_metrics()
        with metrics.time_method("rank"):
            # Extract must-have requirements from job description
            jd_text = self._read_file(job_description["path"])
            jd_parsed = parse_job_description(jd_text)
            
            ranking = rank_candidates(jd_text, reports, jd_parsed.must_have)
            return ranking
    
    def cleanup(self):
        """Clean up temp directory."""
        if self.temp_dir and os.path.exists(self.temp_dir):
            import shutil
            shutil.rmtree(self.temp_dir, ignore_errors=True)


# For backwards compatibility
def create_interviewer() -> InterviewerSystem:
    return InterviewerSystem()