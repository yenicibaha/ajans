#!/usr/bin/env python3
"""
Automated Unit & Integration Tests for AJANS Universal Multi-AI Engine
Tests Claude, Gemini, and OpenAI/DeepSeek/OpenRouter/Ollama clients, tool translation,
history sanitization, token compaction, workspace boundaries, and secret hygiene.
"""

import os
import time
import sys
import json
import tempfile
import unittest

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ENGINE_DIR = os.path.join(PROJECT_ROOT, "engine")
sys.path.insert(0, ENGINE_DIR)

from gemini_client import GeminiClient, TOOL_DECLARATIONS
from claude_client import ClaudeClient, convert_tools_to_anthropic
from openai_client import OpenAICompatibleClient, convert_tools_to_openai
from agy_client import parse_agy_json_output, parse_claude_json_output, normalize_model
import agy_ctl
import account_pool
import ecc_loader
import graphify_mem
import git_ops
import media_factory
import mobile_bridge
import workspace_cfg
import apple_hig
import ledger
import worker
import tools
import video_assets

# Tests must never open desktop apps (FreeLLMAPI) when a gateway port is closed.
os.environ["AJANS_NO_APP_LAUNCH"] = "1"

# Tests must never call real Gemini (agy) for scene images or voiceover: approve() runs asset generation,
# which made the suite spend quota and take minutes per scene. Force the dry run for the whole module.
_real_generate_assets = video_assets.generate
video_assets.generate = lambda cdir, script, cfg, dry_run=True: _real_generate_assets(cdir, script, cfg, dry_run=True)


class MultiAIEngineTest(unittest.TestCase):
    def test_provider_inference(self):
        self.assertEqual(worker.infer_provider_from_model("gemini-pro-orchestrator"), "agy")
        self.assertEqual(worker.infer_provider_from_model("gemini-3.8-flash-high"), "agy")
        self.assertEqual(worker.infer_provider_from_model("gemini-3.8-flash-medium"), "agy")
        self.assertEqual(worker.infer_provider_from_model("agy/gemini-4-neon-high"), "agy")
        self.assertEqual(worker.infer_provider_from_model("claude-sonnet-4-6"), "claude")
        self.assertEqual(worker.infer_provider_from_model("claude-opus-4-6"), "claude")
        self.assertEqual(worker.infer_provider_from_model("gemini-2.5-pro"), "gemini")
        self.assertEqual(worker.infer_provider_from_model("gpt-4.1"), "openai")
        self.assertEqual(worker.infer_provider_from_model("o4-mini"), "openai")
        self.assertEqual(worker.infer_provider_from_model("deepseek-reasoner"), "deepseek")
        self.assertEqual(worker.infer_provider_from_model("anthropic/claude-sonnet-4-6"), "openrouter")
        self.assertEqual(worker.infer_provider_from_model("grok-3"), "grok")
        self.assertEqual(worker.infer_provider_from_model("llama-3.3-70b-versatile"), "groq")
        self.assertEqual(worker.infer_provider_from_model("ollama/qwen2.5-coder:14b"), "ollama")
        self.assertEqual(worker.infer_provider_from_model("qwen2.5-coder:7b"), "ollama")

    def test_agy_json_parser_and_command_bus(self):
        sample_stdout = (
            "⠋ Thinking...\n"
            '{"conversation_id":"conv-123","status":"SUCCESS","response":"Done!","num_turns":2,'
            '"usage":{"input_tokens":500,"output_tokens":40,"thinking_tokens":10,"cache_read_tokens":400,"total_tokens":550}}\n'
        )
        parsed = parse_agy_json_output(sample_stdout)
        self.assertIsNotNone(parsed)
        self.assertEqual(parsed["conversation_id"], "conv-123")
        self.assertEqual(parsed["usage"]["total_tokens"], 550)

        # Test Manager -> Worker command dispatch & report lifecycle in temp dir
        orig_cmd_dir = agy_ctl.COMMANDS_DIR
        orig_rep_dir = agy_ctl.REPORTS_DIR
        orig_req_dir = agy_ctl.REQUESTS_DIR
        with tempfile.TemporaryDirectory() as tmp:
            try:
                agy_ctl.COMMANDS_DIR = os.path.join(tmp, "commands")
                agy_ctl.REPORTS_DIR = os.path.join(tmp, "commands", "reports")
                agy_ctl.REQUESTS_DIR = os.path.join(tmp, "requests")

                dispatched = agy_ctl.dispatch_command("backend", "Build /api/tasks", task_id="BE-01")
                self.assertEqual(dispatched["status"], "PENDING")
                self.assertEqual(len(agy_ctl.get_active_commands_summary()), 1)

                popped = agy_ctl.pop_next_pending_command("backend")
                self.assertIsNotNone(popped)
                self.assertEqual(popped["status"], "RUNNING")

                agy_ctl.complete_command(popped, "Implemented and tested /api/tasks", status="DONE")
                self.assertEqual(len(agy_ctl.get_active_commands_summary()), 0)
                # Regression guard: completed commands must NEVER trigger has_pending_command!
                self.assertFalse(agy_ctl.has_pending_command("backend"))
                self.assertTrue(agy_ctl.has_unread_reports())

                reports = agy_ctl.consume_unread_reports()
                self.assertEqual(len(reports), 1)
                self.assertEqual(reports[0]["task_id"], "BE-01")
                self.assertFalse(agy_ctl.has_unread_reports())
                self.assertEqual(len(agy_ctl.consume_unread_reports()), 0)
            finally:
                agy_ctl.COMMANDS_DIR = orig_cmd_dir
                agy_ctl.REPORTS_DIR = orig_rep_dir
                agy_ctl.REQUESTS_DIR = orig_req_dir

    def test_anthropic_tool_conversion_and_caching(self):
        anth_tools = convert_tools_to_anthropic(TOOL_DECLARATIONS)
        self.assertEqual(len(anth_tools), len(TOOL_DECLARATIONS))
        self.assertIn("input_schema", anth_tools[0])
        # Verify Ephemeral Prompt Caching marker on final tool
        self.assertEqual(anth_tools[-1].get("cache_control"), {"type": "ephemeral"})

    def test_openai_tool_conversion(self):
        oa_tools = convert_tools_to_openai(TOOL_DECLARATIONS)
        self.assertEqual(len(oa_tools), len(TOOL_DECLARATIONS))
        self.assertEqual(oa_tools[0]["type"], "function")
        self.assertIn("parameters", oa_tools[0]["function"])

    def test_claude_history_sanitization_and_compaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = ClaudeClient(api_key="test", model="claude-sonnet-4-6", role="lead", project_root=tmp)
            # Inject orphan tool_use without tool_result
            client.history = [
                {"role": "user", "content": "Read PRD"},
                {"role": "assistant", "content": [{"type": "tool_use", "id": "toolu_123", "name": "read_file", "input": {"path": "specs/PRD.md"}}]},
                {"role": "user", "content": "Next instruction"},
            ]
            client._sanitize_history()
            # Ensure tool_result was synthesized so Anthropic API never throws HTTP 400
            self.assertEqual(client.history[2]["role"], "user")
            self.assertTrue(any(isinstance(b, dict) and b.get("type") == "tool_result" for b in client.history[2]["content"]))

    def test_openai_history_sanitization_and_compaction(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = OpenAICompatibleClient(api_key="ollama", model="qwen2.5-coder:14b", provider="ollama", role="backend", project_root=tmp)
            client.history = [
                {"role": "user", "content": "Check files"},
                {"role": "assistant", "content": "", "tool_calls": [{"id": "call_abc", "function": {"name": "read_file", "arguments": "{}"}}]},
                {"role": "user", "content": "Continue"},
            ]
            client._sanitize_history()
            self.assertEqual(client.history[2]["role"], "tool")
            self.assertEqual(client.history[2]["tool_call_id"], "call_abc")

    def test_role_directory_boundaries(self):
        res1 = tools.write_file("frontend/hack.js", "bad", role="backend")
        self.assertIn("Boundary Error", res1)
        res2 = tools.write_file("backend/hack.py", "bad", role="frontend")
        self.assertIn("Boundary Error", res2)
        res3 = tools.write_file(".env", "LEAK=1", role="lead")
        self.assertIn("Security Error", res3)

    def test_env_secrets_never_reach_git(self):
        """`.env` is where the operator keeps local keys (FREELLMAPI_KEY, ...): it must stay ignored and untracked."""
        import subprocess
        ignored = subprocess.run(["git", "-C", PROJECT_ROOT, "check-ignore", "-q", ".env"]).returncode == 0
        self.assertTrue(ignored, ".env must be listed in .gitignore")
        tracked = subprocess.run(["git", "-C", PROJECT_ROOT, "ls-files", "--error-unmatch", ".env"],
                                 capture_output=True).returncode == 0
        self.assertFalse(tracked, ".env is tracked by git: run `git rm --cached .env`")

    def test_usage_ledger_and_office_ui_contracts(self):
        with tempfile.TemporaryDirectory() as tmp:
            ledger.append_usage_entry(
                project_root=tmp,
                role="lead",
                provider="agy",
                model="gemini-3.8-flash-high",
                prompt_tokens=1200,
                cached_tokens=800,
                output_tokens=250,
                thoughts_tokens=50,
                total_tokens=1500,
                turns=2,
            )
            ledger_path = os.path.join(tmp, "collaboration", "metrics", "usage_ledger.jsonl")
            self.assertTrue(os.path.exists(ledger_path))
            with open(ledger_path, "r", encoding="utf-8") as f:
                row = json.loads(f.readline())
            self.assertEqual(row["role"], "lead")
            self.assertEqual(row["turns"], 2)
            self.assertEqual(row["netPromptTokens"], 400)
            self.assertEqual(row["netTotalTokens"], 700)
            self.assertEqual(row["totalTokens"], 1500)

        # Verify coffee system is removed and full-English ECC Studio features exist
        html_path = os.path.join(PROJECT_ROOT, "dashboard", "public", "index.html")
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()
        self.assertNotIn("/api/action/coffee", html)
        self.assertIn("manager-prompt-input", html)
        self.assertIn("Employee of the Day", html)
        self.assertIn("Produced Deliverables", html)
        self.assertIn("Token Usage", html)
        self.assertIn("AI Accounts &amp; Quotas", html)
        self.assertIn("WAITING LOUNGE", html)
        self.assertIn("Security Officer", html)
        self.assertIn("GitHub &amp; Checkpoints", html)
        self.assertIn("Marketing · Nova, Iris, Kai", html)
        self.assertIn("% Used", html)
        self.assertIn("setTokenPeriod('daily')", html)
        self.assertIn("setTokenPeriod('monthly')", html)
        from agy_client import AGY_KNOWN_MODELS
        for r_model in worker.DEFAULT_ROLE_MODELS["agy"].values():
            self.assertTrue(r_model in AGY_KNOWN_MODELS or r_model in account_pool.CLAUDE_MODEL_ALIASES, r_model)
        for r in ("security", "designer", "devops", "media"):
            self.assertIn(r, agy_ctl.VALID_ROLES)
            self.assertIn(r, worker.DEFAULT_ROLE_MODELS["agy"])

    def test_legacy_firefly_reel_is_retired(self):
        # The dashboard brief box used to call this and produced English emoji reels; it is hard-disabled now.
        res = media_factory.create_campaign_reel("neden çalışmıyon", platform="tiktok", tier="T1")
        self.assertFalse(res["ok"])
        self.assertTrue(res.get("retired"))
        import subprocess
        out = subprocess.run([sys.executable, os.path.join(ENGINE_DIR, "media_factory.py"), "create", "x"], capture_output=True, text=True)
        self.assertNotEqual(out.returncode, 0)

    def test_mobile_bridge_pwa_and_ota_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "frontend"), exist_ok=True)
            with open(os.path.join(tmp, "frontend", "index.html"), "w", encoding="utf-8") as f:
                f.write("<!doctype html><html><head><title>App</title></head><body>Hi</body></html>")
            res = mobile_bridge.build_pwa_and_zip_bundle(project_root=tmp)
            self.assertTrue(res["ok"])
            self.assertTrue(res["build"]["fileName"].endswith(".zip"))
            self.assertTrue(os.path.exists(os.path.join(tmp, "frontend", "manifest.webmanifest")))

            # Verify crisp 180x180 PNG Apple Touch Icon & .ipa Payload packager for iPhone
            icon_path = os.path.join(tmp, "apple-touch-icon.png")
            mobile_bridge.generate_apple_touch_icon_png(icon_path, 180)
            with open(icon_path, "rb") as icf:
                self.assertEqual(icf.read(8), b"\x89PNG\r\n\x1a\n")

            fake_app = os.path.join(tmp, "Runner.app")
            os.makedirs(fake_app, exist_ok=True)
            with open(os.path.join(fake_app, "Info.plist"), "w", encoding="utf-8") as pf:
                pf.write("<plist></plist>")
            ipa_out = os.path.join(tmp, "test.ipa")
            mobile_bridge.package_app_bundle_to_ipa(fake_app, ipa_out)
            self.assertTrue(os.path.exists(ipa_out))

    def test_ecc_graphify_and_git_technical_summary(self):
        manifest = ecc_loader.get_ecc_manifest()
        self.assertEqual(manifest["baseRepo"], "github.com/affaan-m/ECC")
        harness = ecc_loader.load_ecc_role_harness("security")
        self.assertIn("github.com/affaan-m/ECC", harness)

        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "backend"), exist_ok=True)
            with open(os.path.join(tmp, "backend", "app.js"), "w", encoding="utf-8") as bf:
                bf.write("app.get('/api/health', (req, res) => res.json({ok:true}));\n")
            g = graphify_mem.build_knowledge_graph(tmp)
            self.assertEqual(g["nodeCount"], 1)
            graphify_mem.record_completed_task("BE-01", "backend", "Implemented /api/health endpoint", ["backend/app.js"], "a1b2c3d", project_root=tmp)
            cp = graphify_mem.save_named_checkpoint("Health milestone", role="lead", git_sha="a1b2c3d", project_root=tmp)
            self.assertEqual(cp["id"], "CP_001")
            digest = graphify_mem.build_agent_memory_digest("lead", project_root=tmp)
            self.assertIn("ALREADY COMPLETED TASKS", digest)
            self.assertIn("BE-01", digest)

        tech = git_ops.generate_technical_summary("feat(be): add health", ["backend/app.js"], 12, 2, "Added REST health check.")
        self.assertIn("+12/-2", tech)
        hist = git_ops.get_technical_commit_history(limit=3)
        self.assertIn("commits", hist)

        # Verify Flutter (.dart) stack detection & Graphify Dart widget indexing
        with tempfile.TemporaryDirectory() as tmp_fl:
            os.makedirs(os.path.join(tmp_fl, "frontend", "lib"), exist_ok=True)
            with open(os.path.join(tmp_fl, "frontend", "pubspec.yaml"), "w", encoding="utf-8") as pf:
                pf.write("name: sample_flutter\n")
            with open(os.path.join(tmp_fl, "frontend", "lib", "map_screen.dart"), "w", encoding="utf-8") as df:
                df.write("import 'package:flutter/material.dart';\nclass MapScreen extends StatefulWidget {}\n")
            st = workspace_cfg.detect_workspace_stack(tmp_fl)
            self.assertTrue(st["isFlutter"])
            fg = graphify_mem.build_knowledge_graph(tmp_fl)
            self.assertTrue(any("widget:MapScreen" in n.get("symbols", []) for n in fg["nodes"]))

        # Verify Apple HIG DocC JSON parser & prompt history attachment formatter
        sample_hig = {
            "metadata": {"title": "SF Symbols"},
            "abstract": [{"type": "text", "text": "SF Symbols integrate with the San Francisco system font."}],
            "primaryContentSections": [{
                "kind": "content",
                "content": [
                    {"type": "heading", "text": "Rendering"},
                    {"type": "paragraph", "inlineContent": [{"type": "text", "text": "Use system colors and hierarchy rendering modes."}]},
                ],
            }],
            "references": {"doc://com.apple.HIG/design/Human-Interface-Guidelines/color": {}},
        }
        parsed_hig = apple_hig.parse_hig_page_json("sf-symbols", sample_hig)
        self.assertEqual(parsed_hig["title"], "SF Symbols")
        self.assertTrue(parsed_hig["sourceUrl"].endswith("/sf-symbols.json"))
        self.assertIn("color", parsed_hig["linkedSlugs"])
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as tf:
            tf.write("Apple HIG sample note")
            tpath = tf.name
        try:
            att_txt = worker._format_attachments_block([{"name": "note.txt", "path": tpath, "sizeKB": 1}])
            self.assertIn("Apple HIG sample note", att_txt)
        finally:
            os.remove(tpath)

        # Free Tier Mode is retired: the toggle file no longer restricts routing.
        with tempfile.TemporaryDirectory() as tmp_ft:
            mdir = os.path.join(tmp_ft, "collaboration", "metrics")
            os.makedirs(mdir, exist_ok=True)
            with open(os.path.join(mdir, "free_tier_mode.json"), "w", encoding="utf-8") as ftf:
                json.dump({"enabled": True}, ftf)
            from agy_client import AgyClient
            cli = AgyClient.__new__(AgyClient)
            cli.role = "backend"
            cli.tier = "HIGH"
            cli.primary_model = "gemini-4-hydrogen-high"
            cli.active_model = "gemini-4-hydrogen-high"
            cli.project_root = tmp_ft
            cli.metrics_dir = mdir
            self.assertFalse(cli.is_free_tier_only())
            # Unpinned dashboard picks never override pool routing; pinned ones do.
            with open(os.path.join(mdir, "backend_config.json"), "w", encoding="utf-8") as cf:
                json.dump({"model": "gemini-3.8-flash-low"}, cf)
            cli.check_dynamic_config()
            self.assertIsNone(cli._dashboard_override)
            with open(os.path.join(mdir, "backend_config.json"), "w", encoding="utf-8") as cf:
                json.dump({"model": "opus", "pinned": True}, cf)
            cli.check_dynamic_config()
            self.assertEqual(cli._dashboard_override, "opus")

        # Verify Telegram build selector prefers .ipa over .zip on Flutter workspaces
        with tempfile.TemporaryDirectory() as tmp_fl_bld:
            os.makedirs(os.path.join(tmp_fl_bld, "frontend"), exist_ok=True)
            with open(os.path.join(tmp_fl_bld, "frontend", "pubspec.yaml"), "w", encoding="utf-8") as pf:
                pf.write("name: demo_app\n")
            bdir = os.path.join(tmp_fl_bld, "collaboration", "builds")
            os.makedirs(bdir, exist_ok=True)
            with open(os.path.join(bdir, "old.zip"), "wb") as zf:
                zf.write(b"PK\x03\x04zip")
            with open(os.path.join(bdir, "demo_ios_test.ipa"), "wb") as ipf:
                ipf.write(b"PK\x03\x04ipa")
            with open(os.path.join(bdir, "builds_manifest.json"), "w", encoding="utf-8") as mf:
                json.dump({"builds": [
                    {"id": "B_ZIP", "fileName": "old.zip"},
                    {"id": "B_IPA", "fileName": "demo_ios_test.ipa"},
                ]}, mf)
            chosen, err = mobile_bridge.select_preferred_build_file(file_name="old.zip", project_root=tmp_fl_bld)
            self.assertIsNone(err)
            self.assertEqual(chosen, "demo_ios_test.ipa")


class TestAccountPoolAndRecovery(unittest.TestCase):
    def _cfg(self):
        return json.loads(json.dumps(account_pool.DEFAULT_CONFIG))

    def test_routing_paid_first_then_free_hydrogen(self):
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "state.json")
            cfg = self._cfg()
            st = account_pool.read_state(sp)
            lead = account_pool.plan_candidates("lead", cfg=cfg, state=st)
            self.assertEqual(lead[0]["account"]["id"], "claude")
            self.assertEqual(lead[0]["model"], "opus")
            self.assertEqual(lead[1]["account"]["id"], "gemini-paid")
            self.assertEqual(lead[1]["model"], "claude-opus-4-6-thinking")

            fe = account_pool.plan_candidates("frontend", cfg=cfg, state=st)
            self.assertEqual(fe[0]["account"]["id"], "gemini-paid")
            # Paid Gemini Pro exhausted -> automatic failover to free accounts on Hydrogen.
            account_pool.set_cooldown("gemini-paid", None, "quota", 600, state_path=sp)
            st = account_pool.read_state(sp)
            fe2 = account_pool.plan_candidates("frontend", cfg=cfg, state=st)
            self.assertTrue(fe2 and all(c["account"]["plan"] == "free" for c in fe2))
            self.assertTrue(fe2[0]["model"].startswith("gemini-4-hydrogen"))
            self.assertEqual(fe2[-1]["model"], "gemini-3.8-flash-high")  # Flash is always the last resort
            # A quota hit on one free account removes only that account.
            account_pool.set_cooldown(fe2[0]["account"]["id"], fe2[0]["model"], "quota", 600, state_path=sp)
            st = account_pool.read_state(sp)
            self.assertLess(len(account_pool.plan_candidates("frontend", cfg=cfg, state=st)), len(fe2))


            # Model override is routed to the matching CLI kind first.
            ov = account_pool.plan_candidates("qa", cfg=cfg, state=st, model_override="sonnet")
            self.assertEqual(ov[0]["account"]["id"], "claude")

            # Account-wide cooldown removes every model on that account.
            account_pool.set_cooldown("claude", None, "claude_limit", 600, state_path=sp)
            st = account_pool.read_state(sp)
            self.assertNotIn("claude", [c["account"]["id"] for c in account_pool.plan_candidates("lead", cfg=cfg, state=st)])

    def test_failure_classification_and_parsers(self):
        self.assertEqual(account_pool.classify_failure("agy", "Error: Please sign in to view available models.")[0], "needs_login")
        self.assertEqual(account_pool.classify_failure("agy", "RESOURCE_EXHAUSTED: quota exceeded")[1], "group")
        self.assertEqual(account_pool.classify_failure("claude_cli", "Claude usage limit reached")[1], "account")
        self.assertEqual(account_pool.cooldown_seconds_for("quota", "please retry in 5 minutes", self._cfg()), 300)
        self.assertEqual(normalize_model("gemini-pro-orchestrator"), "gemini-pro-orchestrator")  # real paid model
        self.assertEqual(normalize_model("gemini-4-neon-high"), "gemini-4-neon-high")
        self.assertEqual(normalize_model("gemini-4-carbon"), "gemini-4-carbon-high")
        self.assertEqual(account_pool.model_kind("opus"), "claude_cli")
        self.assertEqual(account_pool.model_kind("claude-sonnet-4-6"), "agy")  # served by agy, not the Claude CLI
        self.assertEqual(account_pool.model_kind("gemini-3.8-flash-high"), "agy")
        out = '{"type":"result","subtype":"success","is_error":false,"result":"done","session_id":"s1","usage":{"input_tokens":3}}'
        self.assertEqual(parse_claude_json_output(out)["session_id"], "s1")

    def test_orphaned_running_command_is_reclaimed(self):
        orig = (agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR, agy_ctl.REQUESTS_DIR)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                agy_ctl.COMMANDS_DIR = os.path.join(tmp, "commands")
                agy_ctl.REPORTS_DIR = os.path.join(tmp, "commands", "reports")
                agy_ctl.REQUESTS_DIR = os.path.join(tmp, "requests")
                agy_ctl.dispatch_command("frontend", "Build login screen", task_id="FE-01")
                cmd = agy_ctl.pop_next_pending_command("frontend")
                self.assertEqual(cmd["attempts"], 1)
                # Simulate the worker dying mid-task.
                cmd["workerPid"] = 999999
                agy_ctl.atomic_write_json(os.path.join(agy_ctl.COMMANDS_DIR, "frontend", cmd["id"] + ".json"), cmd)
                self.assertEqual(agy_ctl.recover_stale_commands("frontend"), [(cmd["id"], "requeued")])
                self.assertTrue(agy_ctl.has_pending_command("frontend"))

                # Requeue with notBefore hides it until the cooldown passes.
                again = agy_ctl.pop_next_pending_command("frontend")
                agy_ctl.requeue_command(again, not_before=9999999999)
                self.assertFalse(agy_ctl.has_pending_command("frontend"))
                self.assertIsNone(agy_ctl.pop_next_pending_command("frontend"))

                # Past the retry budget, the command is closed with a report for Leo.
                again["status"] = "RUNNING"
                again["attempts"] = agy_ctl.MAX_COMMAND_ATTEMPTS
                again["workerPid"] = 999999
                agy_ctl.atomic_write_json(os.path.join(agy_ctl.COMMANDS_DIR, "frontend", again["id"] + ".json"), again)
                self.assertEqual(agy_ctl.recover_stale_commands("frontend"), [(again["id"], "failed")])
                self.assertEqual(agy_ctl.get_active_commands_summary(), [])
                self.assertTrue(agy_ctl.has_unread_reports())
        finally:
            agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR, agy_ctl.REQUESTS_DIR = orig

    def test_live_quota_parsing_routing_and_duplicates(self):
        agy_out = json.dumps({"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": [
            {"name": "Gemini Models", "buckets": [
                {"window": "weekly", "remaining_fraction": 0.66, "reset_time": "2026-12-03T23:39:44Z"},
                {"window": "5h", "remaining_fraction": 0.01, "reset_time": "2026-11-28T16:15:38Z"}]},
            {"name": "Claude and GPT models", "buckets": [
                {"window": "5h", "remaining_fraction": 1, "reset_time": "2026-11-28T20:17:35Z"}]}]}}})
        groups = account_pool.parse_agy_quota(agy_out)
        self.assertAlmostEqual(groups["gemini"]["5h"]["remaining"], 0.01)
        self.assertEqual(groups["3p"]["5h"]["remaining"], 1.0)
        cl = account_pool.parse_claude_usage(json.dumps({"result": "Current session: 37% used · resets 6:40pm\nCurrent week (all models): 5% used · resets Nov 30"}))
        self.assertAlmostEqual(cl["claude"]["5h"]["remaining"], 0.63)
        self.assertAlmostEqual(cl["claude"]["weekly"]["remaining"], 0.95)

        self.assertEqual(account_pool.model_kind("claude-opus-4-6-thinking"), "agy")
        self.assertEqual(account_pool.model_group("claude-opus-4-6-thinking"), "3p")
        self.assertEqual(account_pool.model_group("gemini-4-hydrogen-high"), "gemini")
        self.assertEqual(account_pool.model_group("opus"), "claude")

        import time as _t
        cfg = json.loads(json.dumps(account_pool.DEFAULT_CONFIG))
        st = {"cooldowns": {}, "inflight": {}, "lastUsed": {}, "quota": {
            "gemini-paid": {"fetchedAt": _t.time(), "groups": groups},
            "gemini-free-3": {"fetchedAt": _t.time(), "groups": groups},
            "claude": {"fetchedAt": _t.time(), "groups": {"claude": {"5h": {"remaining": 0.1}}}}}}
        fe = account_pool.plan_candidates("frontend", cfg=cfg, state=st)
        # Paid Gemini 5h bucket nearly empty -> skipped; agy Claude bucket still usable for Leo.
        self.assertNotIn("gemini-paid", [c["account"]["id"] for c in fe])
        lead = account_pool.plan_candidates("lead", cfg=cfg, state=st)
        self.assertNotEqual(lead[0]["model"], "opus")  # below the 20% operator reserve
        self.assertEqual((lead[0]["account"]["id"], lead[0]["model"]), ("gemini-paid", "claude-opus-4-6-thinking"))
        self.assertEqual(account_pool.detect_duplicate_accounts(st), {"gemini-paid": ["gemini-free-3"], "gemini-free-3": ["gemini-paid"]})

    def test_nova_autopilot_scheduling(self):
        import worker
        orig = (worker.MARKETING_CFG_PATH, worker.MARKETING_STATE_PATH, agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR, agy_ctl.REQUESTS_DIR)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                worker.MARKETING_CFG_PATH = os.path.join(tmp, "marketing.json")
                worker.MARKETING_STATE_PATH = os.path.join(tmp, "autopilot_state.json")
                agy_ctl.COMMANDS_DIR = os.path.join(tmp, "commands")
                agy_ctl.REPORTS_DIR = os.path.join(tmp, "commands", "reports")
                agy_ctl.REQUESTS_DIR = os.path.join(tmp, "requests")
                with open(worker.MARKETING_CFG_PATH, "w") as f:
                    json.dump({"enabled": True, "intervalMinutes": 60, "maxPostsPerDay": 2, "quietHours": [], "pillars": ["feature spotlight"]}, f)
                cmd = worker.maybe_schedule_marketing_autopilot()
                self.assertTrue(cmd and cmd["task_id"].startswith("MKT-AUTO-"))
                # Default output is single-language slogan posters (operator decision 2026-11-29).
                self.assertIn("poster_render.py", cmd["instruction"])
                self.assertIn("ONE LANGUAGE ONLY", cmd["instruction"])
                self.assertIn("never publish", cmd["instruction"])
                # Pending campaign or interval not elapsed -> no duplicate scheduling.
                self.assertIsNone(worker.maybe_schedule_marketing_autopilot())
        finally:
            (worker.MARKETING_CFG_PATH, worker.MARKETING_STATE_PATH, agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR, agy_ctl.REQUESTS_DIR) = orig

    def test_claim_spreads_simultaneous_workers(self):
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "state.json")
            cfg = json.loads(json.dumps(account_pool.DEFAULT_CONFIG))
            st = account_pool.read_state(sp)
            cands = [c for c in account_pool.plan_candidates("media", cfg=cfg, state=st) if c["model"] == "gemini-4-hydrogen-high"]
            # Three workers holding the same stale candidate list must land on different accounts.
            picked = []
            for fake_pid in ("101", "102", "103"):
                c = account_pool.claim_candidate(cands, state_path=sp)
                picked.append(c["account"]["id"])
                with account_pool._locked_state(sp) as s2:
                    s2["inflight"][c["account"]["id"]] = {fake_pid: 1.0, **{k: v for k, v in s2["inflight"].get(c["account"]["id"], {}).items() if k != str(os.getpid())}}
            self.assertEqual(len(set(picked[:3])), 3)

    def test_heavy_jobs_run_one_at_a_time(self):
        import subprocess
        import time
        import heavy_lock
        # Classification: only heavy invocations take the slot.
        self.assertTrue(heavy_lock.is_heavy("flutter", ["test", "test/widget_test.dart"]))
        self.assertTrue(heavy_lock.is_heavy("flutter", ["--no-color", "build", "ios"]))
        self.assertFalse(heavy_lock.is_heavy("flutter", ["analyze"]))
        self.assertFalse(heavy_lock.is_heavy("flutter", ["pub", "get"]))
        self.assertTrue(heavy_lock.is_heavy("xcodebuild", ["-workspace", "Runner.xcworkspace", "build"]))
        self.assertFalse(heavy_lock.is_heavy("xcodebuild", ["-version"]))
        self.assertTrue(heavy_lock.is_heavy("npx", ["firebase", "emulators:exec", "npm test"]))
        self.assertFalse(heavy_lock.is_heavy("npx", ["firebase", "deploy"]))
        # Agent env puts the shims first and marks the process as an agent.
        env = account_pool.env_for_account({"id": "x", "kind": "agy"}, role="frontend")
        self.assertTrue(env["PATH"].startswith(account_pool.HEAVY_SHIM_DIR))
        self.assertEqual(env["AJANS_AGENT"], "1")
        self.assertEqual(env["AJANS_ROLE"], "frontend")
        # Two concurrent heavy jobs must not overlap; a nested job inside the slot must not deadlock.
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, AJANS_HEAVY_LOCK_PATH=os.path.join(tmp, "heavy.lock"), HEAVY_LOCK_MAX_WAIT="60")
            env.pop("AJANS_HEAVY_LOCK_HELD", None)
            log = os.path.join(tmp, "log.txt")
            script = os.path.join(ENGINE_DIR, "heavy_lock.py")
            job = (f"echo start >> {log}; sleep 1; python3 {script} run -- true; echo end >> {log}")
            t0 = time.time()
            procs = [subprocess.Popen([sys.executable, script, "run", "--", "sh", "-c", job], env=env,
                                      stderr=subprocess.DEVNULL) for _ in range(2)]
            self.assertEqual([p.wait(timeout=30) for p in procs], [0, 0])
            with open(log) as f:
                self.assertEqual(f.read().split(), ["start", "end", "start", "end"])
            self.assertGreaterEqual(time.time() - t0, 2.0)

    def test_poster_render_and_cloudflare_guard(self):
        import poster_render
        import cf_image
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "posters.json"), "w", encoding="utf-8") as f:
                json.dump({"id": "T", "language": "tr", "formats": ["story", "feed"],
                           "posters": [{"slogan": "Akşam simidi, yarı fiyatına.", "subline": "Fırınlardan sürpriz paket",
                                        "badge": "%50–70 indirim", "cta": "Paketini kap"}]}, f, ensure_ascii=False)
            files, item = poster_render.render_campaign(tmp, register=False)
            self.assertEqual([f for f, _ in files], ["poster_01_story.png", "poster_01_feed.png"])
            from PIL import Image
            self.assertEqual(Image.open(os.path.join(tmp, "poster_01_story.png")).size, (1080, 1920))
            self.assertEqual(Image.open(os.path.join(tmp, "poster_01_feed.png")).size, (1080, 1350))
            self.assertTrue(os.path.exists(os.path.join(tmp, "index.html")))
            self.assertIsNone(item)
            # Without credentials Cloudflare refuses cleanly (exit code 2) and never calls the network.
            env = {"CF_AI_SUITE_HOME": tmp, "USER": "nobody-ajans-test"}
            with mock.patch.dict(os.environ, env, clear=False):
                os.environ.pop("CLOUDFLARE_ACCOUNT_ID", None)
                os.environ.pop("CLOUDFLARE_API_TOKEN", None)
                res = cf_image.generate("olive bakery", os.path.join(tmp, "bg.png"))
            self.assertFalse(res["ok"])
            self.assertEqual(res["code"], 2)

    def test_video_script_needs_operator_approval_then_claude(self):
        import video_script
        import heavy_lock
        self.assertTrue(heavy_lock.is_heavy("npx", ["remotion", "render", "src/index.ts", "X", "out.mp4"]))
        orig = (video_script.PROJECT_ROOT, video_script.PREVIEWS_DIR, agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR, agy_ctl.REQUESTS_DIR)
        try:
            with tempfile.TemporaryDirectory() as tmp:
                video_script.PROJECT_ROOT = tmp
                video_script.PREVIEWS_DIR = os.path.join(tmp, "collaboration", "media", "previews")
                agy_ctl.COMMANDS_DIR = os.path.join(tmp, "commands")
                agy_ctl.REPORTS_DIR = os.path.join(tmp, "commands", "reports")
                agy_ctl.REQUESTS_DIR = os.path.join(tmp, "requests")
                cdir = os.path.join(video_script.PREVIEWS_DIR, "campaigns", "MKT-T-1")
                os.makedirs(cdir)
                scenes = [{"duration": 5, "on_screen": "Akşam simidi yarı fiyatına", "voiceover": "Bir cümle.", "visual": "Fırın vitrini"}] * 3
                with open(os.path.join(cdir, "video_script.json"), "w", encoding="utf-8") as f:
                    json.dump({"id": "MKT-T-1", "title": "Test", "language": "tr", "scenes": scenes, "cta": "İndir"}, f, ensure_ascii=False)
                res = video_script.submit(cdir)
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["status"], "AWAITING_SCRIPT_APPROVAL")
                self.assertEqual(os.listdir(os.path.join(tmp, "commands")) if os.path.exists(os.path.join(tmp, "commands")) else [], [])
                res = video_script.approve("MKT-T-1-VID")
                self.assertTrue(res["ok"], res)
                self.assertEqual(res["role"], "director")
                self.assertFalse(os.path.exists(os.path.join(tmp, "commands", "media")))  # Nova no longer renders
                cmds = [_load(os.path.join(tmp, "commands", "director", f)) for f in os.listdir(os.path.join(tmp, "commands", "director"))]
                self.assertEqual(len(cmds), 1)
                self.assertEqual(cmds[0]["task_id"], "MKT-VIDEO-MKT-T-1")
                self.assertEqual(cmds[0]["model"], "sonnet")
                self.assertEqual(account_pool.model_kind(cmds[0]["model"]), "claude_cli")
                self.assertIn("Remotion", cmds[0]["instruction"])
                self.assertFalse(video_script.approve("MKT-T-1-VID")["ok"])  # no double dispatch
        finally:
            (video_script.PROJECT_ROOT, video_script.PREVIEWS_DIR, agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR, agy_ctl.REQUESTS_DIR) = orig


def _dump(obj, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def _load(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


class _TempMarketingEnv:
    """Point video_script / agy_ctl / scout at a temp studio so tests never touch the real pipeline."""

    def __init__(self):
        import video_script
        import scout
        self.vs, self.sc = video_script, scout
        self.tmp = tempfile.TemporaryDirectory()

    def __enter__(self):
        t = self.tmp.name
        self.orig = (self.vs.PROJECT_ROOT, self.vs.PREVIEWS_DIR, agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR,
                     agy_ctl.REQUESTS_DIR, self.sc.STATE_PATH)
        self.vs.PROJECT_ROOT = t
        self.vs.PREVIEWS_DIR = os.path.join(t, "collaboration", "media", "previews")
        agy_ctl.COMMANDS_DIR = os.path.join(t, "commands")
        agy_ctl.REPORTS_DIR = os.path.join(t, "commands", "reports")
        agy_ctl.REQUESTS_DIR = os.path.join(t, "requests")
        self.sc.STATE_PATH = os.path.join(t, "scout_state.json")
        return t

    def __exit__(self, *exc):
        (self.vs.PROJECT_ROOT, self.vs.PREVIEWS_DIR, agy_ctl.COMMANDS_DIR, agy_ctl.REPORTS_DIR,
         agy_ctl.REQUESTS_DIR, self.sc.STATE_PATH) = self.orig
        self.tmp.cleanup()

    def commands(self, role):
        d = os.path.join(agy_ctl.COMMANDS_DIR, role)
        return [_load(os.path.join(d, f)) for f in sorted(os.listdir(d)) if f.endswith(".json")] if os.path.isdir(d) else []


def _write_script(cdir, cid):
    os.makedirs(cdir, exist_ok=True)
    scenes = [{"duration": 5, "on_screen": "1 fiyatına 3 lezzet", "voiceover": "Bir cümle.", "visual": "Fırın vitrini"}] * 3
    with open(os.path.join(cdir, "video_script.json"), "w", encoding="utf-8") as f:
        json.dump({"id": cid, "title": "Test", "language": "tr", "scenes": scenes, "cta": "Paketi ayır"}, f, ensure_ascii=False)


class TestMarketingRoles(unittest.TestCase):
    """Iris (scout) and Kai (director): registration, gates, dashboard approve-with-model path."""

    def test_roles_registered_everywhere(self):
        import re
        for role in ("scout", "director"):
            self.assertIn(role, agy_ctl.VALID_ROLES)
            self.assertIn(role, ecc_loader.ECC_ROLE_BINDINGS)
            self.assertTrue(os.path.exists(os.path.join(PROJECT_ROOT, "prompts", f"{role}.md")))
            for prov in worker.DEFAULT_ROLE_MODELS:
                self.assertIn(role, worker.DEFAULT_ROLE_MODELS[prov], prov)
            self.assertIn(role, worker.DEFAULT_ROLE_TIERS)
        for agent in ("content-scout.md", "video-director.md"):
            self.assertTrue(os.path.exists(os.path.join(PROJECT_ROOT, ".agents", "agents", agent)))
        self.assertIn("ECC Agent Spec — content-scout.md", ecc_loader.load_ecc_role_harness("scout"))
        with open(os.path.join(ENGINE_DIR, "start_engine.sh"), encoding="utf-8") as f:
            start = f.read()
        self.assertIn("--role scout", start)
        self.assertIn("--role director", start)
        with open(os.path.join(PROJECT_ROOT, "stop_engine.sh"), encoding="utf-8") as f:
            self.assertIn("scout director", f.read())
        with open(os.path.join(ENGINE_DIR, "worker.py"), encoding="utf-8") as f:
            self.assertRegex(f.read(), r'choices=\[[^\]]*"scout", "director"\]')
        with open(os.path.join(PROJECT_ROOT, "dashboard", "server.js"), encoding="utf-8") as f:
            srv = f.read()
        self.assertIn("name: 'Iris'", srv)
        self.assertIn("name: 'Kai'", srv)
        self.assertIn("'scout', 'director']", srv)
        with open(os.path.join(PROJECT_ROOT, "dashboard", "public", "index.html"), encoding="utf-8") as f:
            ui = f.read()
        self.assertIn("makeAgent('scout'", ui)
        self.assertIn("makeAgent('director'", ui)
        self.assertNotIn("media_factory.py\" create", srv)

    def test_director_routes_to_claude_only_and_scout_to_gemini_first(self):
        cfg = account_pool.load_config()
        director = cfg["routing"]["director"]
        self.assertTrue(director)
        # Operator order 2026-12-12: the operator's own Claude subscription is never used by the studio.
        for role, rules in cfg["routing"].items():
            self.assertNotIn("claude", [r["use"] for r in rules], role)
        self.assertIn("claude-opus-5-5-high", [r["model"] for r in director])
        scout_rules = cfg["routing"]["scout"]
        self.assertTrue(scout_rules[0]["model"].startswith("gemini-"))
        state = {"inflight": {}, "lastUsed": {}, "cooldowns": {}, "quota": {}, "stats": {}}
        cands = account_pool.plan_candidates("director", model_override="opus", cfg=cfg, state=state)
        self.assertTrue(cands)
        self.assertNotIn("claude", [c["account"]["id"] for c in cands])  # subscription disabled

    def test_director_only_acts_on_operator_approved_scripts(self):
        with _TempMarketingEnv() as t:
            vs = __import__("video_script")
            ok, why, _ = vs.director_gate("SCOUT-1")
            self.assertFalse(ok)
            ok, why, _ = vs.director_gate("MKT-VIDEO-NOPE")
            self.assertFalse(ok)
            cdir = os.path.join(vs.PREVIEWS_DIR, "campaigns", "MKT-G-1")
            _write_script(cdir, "MKT-G-1")
            self.assertTrue(vs.submit(cdir)["ok"])
            pipe = __import__("media_factory").load_pipeline(t)
            pipe["items"][0]["renderTask"] = "MKT-VIDEO-MKT-G-1"  # forged task id without approval
            __import__("media_factory")._atomic_write(os.path.join(t, "collaboration", "media", "pipeline.json"), pipe)
            ok, why, _ = vs.director_gate("MKT-VIDEO-MKT-G-1")
            self.assertFalse(ok)
            self.assertIn("not approved", why)
            self.assertTrue(vs.approve("MKT-G-1-VID", "opus")["ok"])
            ok, why, item_id = vs.director_gate("MKT-VIDEO-MKT-G-1")
            self.assertTrue(ok, why)
            self.assertEqual(item_id, "MKT-G-1-VID")
            self.assertTrue(vs.mark_rendering("MKT-VIDEO-MKT-G-1"))
            self.assertTrue(vs.director_gate("MKT-VIDEO-MKT-G-1")[0])

    def test_dashboard_approve_with_model_path(self):
        import subprocess
        js = ("const m=require(process.argv[1]);console.log(JSON.stringify(["
              "m.mediaActionCommand({action:'approve_script',id:'MKT-A-1-VID',model:'opus'}),"
              "m.mediaActionCommand({action:'approve_script',id:'MKT-A-1-VID;rm -rf /',model:'gpt-9'}),"
              "m.mediaActionCommand({action:'brief',brief:'neden \"çalışmıyon\" $(id)',model:'sonnet'}),"
              "m.mediaActionCommand({action:'create',brief:'eski kutu'}),"
              "m.mediaActionCommand({action:'brief',brief:''})]))")
        out = subprocess.run(["node", "-e", js, os.path.join(PROJECT_ROOT, "dashboard", "media_actions.js")],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        approve_opus, approve_bad, brief, legacy, empty = json.loads(out.stdout)
        self.assertTrue(approve_opus.endswith('video_script.py" approve "MKT-A-1-VID" "opus"'), approve_opus)
        self.assertTrue(approve_bad.endswith('approve "MKT-A-1-VIDrm-rf" "sonnet"'), approve_bad)
        self.assertIn('video_script.py" brief "neden çalışmıyon (id)" "sonnet"', brief)
        self.assertIn("video_script.py\" brief", legacy)  # old 'create' no longer reaches Firefly
        self.assertNotIn("media_factory", legacy)
        self.assertIsNone(empty)
        with _TempMarketingEnv():
            vs = __import__("video_script")
            cdir = os.path.join(vs.PREVIEWS_DIR, "campaigns", "MKT-A-1")
            _write_script(cdir, "MKT-A-1")
            self.assertTrue(vs.submit(cdir)["ok"])
            # Same argv the dashboard builds: approve <id> <model>. It must return at once (the panel waits 15 s)
            # and leave the slow image/voice work to a detached `build` process.
            from unittest import mock
            mf = __import__("media_factory")
            with mock.patch.object(vs.subprocess, "Popen") as popen:
                self.assertEqual(vs.main(["approve", "MKT-A-1-VID", "opus"]), 0)
            self.assertEqual(popen.call_args[0][0][-3:], ["build", "MKT-A-1-VID", "opus"])
            item = vs._find(mf.load_pipeline(vs.PROJECT_ROOT), "MKT-A-1-VID")
            self.assertEqual(item["status"], "SCRIPT_APPROVED")
            self.assertEqual(item["renderModel"], "opus")
            self.assertTrue(item["assetsPending"])
            self.assertFalse(vs.approve("MKT-A-1-VID", "opus", background=True)["ok"])  # no double approval
            self.assertEqual(vs.main(["build", "MKT-A-1-VID", "opus"]), 0)
            item = vs._find(mf.load_pipeline(vs.PROJECT_ROOT), "MKT-A-1-VID")
            self.assertEqual(item["renderRole"], "director")
            self.assertEqual(item["renderTask"], "MKT-VIDEO-MKT-A-1")
            self.assertNotIn("assetsPending", item)
            self.assertFalse(vs.build("MKT-A-1-VID")["ok"])  # no double dispatch
        with open(os.path.join(PROJECT_ROOT, "dashboard", "public", "index.html"), encoding="utf-8") as f:
            ui = f.read()
        self.assertIn('class="ctrl-select render-model"', ui)
        self.assertIn("action: 'approve_script', id, model", ui)
        self.assertIn("action: 'brief'", ui)

    def test_video_brief_creates_claude_script_request_not_a_render(self):
        with _TempMarketingEnv() as t:
            vs = __import__("video_script")
            res = vs.brief("neden çalışmıyon", "opus")
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["status"], "SCRIPT_REQUESTED")
            env = _TempMarketingEnv.__new__(_TempMarketingEnv)
            writer = env.commands("media")
            self.assertEqual(len(writer), 1)
            self.assertEqual(writer[0]["model"], "opus")
            self.assertEqual(account_pool.model_kind(writer[0]["model"]), "claude_cli")
            self.assertIn("Do NOT render", writer[0]["instruction"])
            self.assertEqual(env.commands("director"), [])
            # Operator briefs bypass the pending-script cap.
            for n in range(3):
                c = os.path.join(vs.PREVIEWS_DIR, "campaigns", f"MKT-P-{n}")
                _write_script(c, f"MKT-P-{n}")
                vs.submit(c)
            cid = res["id"][:-4]
            bdir = os.path.join(vs.PREVIEWS_DIR, "campaigns", cid)
            _write_script(bdir, cid)
            sub = vs.submit(bdir)
            self.assertTrue(sub["ok"], sub)
            item = vs._find(__import__("media_factory").load_pipeline(t), res["id"])
            self.assertEqual(item["source"], "operator-brief")
            self.assertEqual(item["operatorBrief"], "neden çalışmıyon")
            self.assertNotIn("🎬", item["title"])

    def test_script_brief_task_skips_poster_pipeline_and_autopilot_switch(self):
        # A brief's script task must not get the poster pipeline (it sent Nova to `MKT-BRIEF-*-SCRIPT/`).
        self.assertTrue(worker.is_script_brief_task("MKT-BRIEF-20261130-234803-SCRIPT"))
        self.assertFalse(worker.is_script_brief_task("MKT-AUTO-20261201-0000"))
        self.assertFalse(worker.is_script_brief_task("MKT-VIDEO-MKT-BRIEF-20261130-234803"))
        self.assertIn("never a folder named after this task ID", worker.media_script_rule())
        old = os.environ.get("AJANS_NO_AUTOPILOT")
        os.environ["AJANS_NO_AUTOPILOT"] = "1"
        try:
            self.assertIsNone(worker.maybe_schedule_marketing_autopilot())
        finally:
            if old is None:
                os.environ.pop("AJANS_NO_AUTOPILOT", None)
            else:
                os.environ["AJANS_NO_AUTOPILOT"] = old

    def test_failed_agy_voiceover_is_not_retried_for_every_scene(self):
        calls = []

        def fake_agy(prompt, cdir, model, expected):
            calls.append(expected)
            if expected.startswith("scene_"):
                open(os.path.join(cdir, expected), "wb").close()
                return True
            return False  # agy wrote no audio file

        orig = (video_assets._run_agy, video_assets._elevenlabs)
        video_assets._run_agy, video_assets._elevenlabs = fake_agy, (lambda text, out: False)
        try:
            with tempfile.TemporaryDirectory() as cdir:
                scenes = [{"duration": 4, "on_screen": "Akşam paketi", "voiceover": "Bir cümle.", "visual": "Fırın"}] * 4
                m = _real_generate_assets(cdir, {"scenes": scenes}, {"tts": "agy"})
        finally:
            video_assets._run_agy, video_assets._elevenlabs = orig
        self.assertEqual([c for c in calls if c.startswith("vo_")], ["vo_01.wav"])
        self.assertEqual(len([c for c in calls if c.startswith("scene_")]), 4)
        self.assertTrue(all(s["captionsOnly"] and s["image"] for s in m["scenes"]))

    def test_freellm_voiceover_via_local_gateway_then_fallback(self):
        import http.server
        import threading
        seen = []

        class FakeGateway(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, self.headers.get("Authorization"), body))
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.end_headers()
                self.wfile.write(b"ID3" + b"\0" * 2048)

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), FakeGateway)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        orig = (video_assets._run_agy, video_assets._freellm_gateway, video_assets._elevenlabs)
        video_assets._run_agy = lambda prompt, cdir, model, expected: open(os.path.join(cdir, expected), "wb").close() or True
        video_assets._elevenlabs = lambda text, out: False
        scenes = [{"duration": 4, "on_screen": "Akşam paketi", "voiceover": "Akşam fırınından seçki.", "visual": "Fırın"}] * 2
        cfg = {"tts": "freellm", "ttsModel": "auto", "ttsVoice": "alloy"}
        try:
            video_assets._freellm_gateway = lambda: (base, "test-key")
            with tempfile.TemporaryDirectory() as cdir:
                m = _real_generate_assets(cdir, {"scenes": scenes}, cfg)
                self.assertEqual([s["audio"] for s in m["scenes"]], ["vo_01.mp3", "vo_02.mp3"])
                self.assertFalse(any(s["captionsOnly"] for s in m["scenes"]))
                self.assertGreater(os.path.getsize(os.path.join(cdir, "vo_01.mp3")), 1024)
            path, auth, body = seen[0]
            self.assertEqual((path, auth), ("/v1/audio/speech", "Bearer test-key"))
            self.assertEqual((body["input"], body["voice"], body["model"]), ("Akşam fırınından seçki.", "alloy", "auto"))
            # Gateway down: no hang, falls through to the fallback, scenes stay captions-only.
            video_assets._freellm_gateway = lambda: None
            with tempfile.TemporaryDirectory() as cdir:
                m = _real_generate_assets(cdir, {"scenes": scenes}, cfg)
                self.assertTrue(all(s["captionsOnly"] and s["audio"] is None for s in m["scenes"]))
        finally:
            video_assets._run_agy, video_assets._freellm_gateway, video_assets._elevenlabs = orig
            srv.shutdown()
            srv.server_close()

    def test_gateway_audio_saved_with_its_real_format(self):
        pcm = b"\x01\x00" * 2000
        ext, data = video_assets._audio_format(pcm, "audio/L16;codec=pcm;rate=24000")
        self.assertEqual((ext, data[:4]), ("wav", b"RIFF"))
        self.assertEqual(video_assets._audio_format(data, "audio/wav")[0], "wav")
        self.assertEqual(video_assets._audio_format(b"ID3" + b"\0" * 10, "")[0], "mp3")
        self.assertEqual(video_assets._audio_format(b"OggS" + b"\0" * 10, "")[0], "ogg")

    def test_scout_lint_and_pixel_poster_render(self):
        import scout
        import poster_render
        from PIL import Image
        with tempfile.TemporaryDirectory() as cdir:
            os.makedirs(os.path.join(cdir, "screens"))
            Image.new("RGB", (390, 844), (240, 240, 235)).save(os.path.join(cdir, "screens", "scene_01.png"))
            ideas = {"id": "SCOUT-T", "ideas": [
                {"title": "Paket açılışı", "screen": "screens/scene_01.png", "hook": "55 TL'ye boyoz ve gevrek", "copy": "Akşam fırından al"},
                {"title": "Harita", "screen": "screens/scene_01.png", "hook": "Bornova'da 4 fırın", "copy": "Yakındaki paketleri gör"}]}
            posters = {"id": "SCOUT-T", "title": "t", "language": "tr", "style": "pixel", "formats": ["story"],
                       "posters": [{"screenshot": "screens/scene_01.png", "slogan": "1 fiyatına 3 lezzet",
                                    "subline": "Akşam fırın paketleri", "badge": "%60 indirim", "cta": "Paketi ayır"}],
                       "captions": {"instagram": "Fırının gün sonu paketi seni bekliyor."}, "hashtags": ["#DemoApp", "#City"]}
            _dump(ideas, os.path.join(cdir, "ideas.json"))
            _dump(posters, os.path.join(cdir, "posters.json"))
            self.assertEqual(scout.lint(cdir), [])
            files, _ = poster_render.render_campaign(cdir, register=False)
            self.assertEqual([f for f, _ in files], ["poster_01_story.png"])
            img = Image.open(os.path.join(cdir, "poster_01_story.png"))
            self.assertEqual(img.size, (1080, 1920))
            self.assertEqual(img.getpixel((5, 5))[:3], poster_render.PIXEL["cream"])
            # Emojis, English words, filler and fake screens are all rejected.
            bad = dict(posters, posters=[{"screenshot": "screens/mockup.png", "slogan": "Save food now 🔥",
                                          "subline": "inanılmaz fırsat", "cta": "Download"}])
            _dump(bad, os.path.join(cdir, "posters.json"))
            errs = " | ".join(scout.lint(cdir))
            for needle in ("emoji", "English word", "filler", "mockup.png"):
                self.assertIn(needle, errs)

    def test_scout_capture_reuses_real_captures_and_autopilot_interval(self):
        import scout
        with _TempMarketingEnv() as t:
            repo = os.path.join(t, "app")
            cap = os.path.join(repo, "artifacts", "e2e_ios", "20261128T230224Z", "captures")
            os.makedirs(cap)
            from PIL import Image
            Image.new("RGB", (10, 10)).save(os.path.join(cap, "scene_01.png"))
            cfg = dict(scout.DEFAULT_SCOUT_CFG, appRepo=repo, quietHours=[], language="tr")
            res = scout.capture(os.path.join(t, "SCOUT-X"), reuse=True, cfg=cfg)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["screens"], ["screens/scene_01.png"])
            from datetime import datetime
            noon = datetime(2026, 11, 30, 12, 0)
            first = scout.dispatch(now=noon, cfg=cfg)
            self.assertIsNotNone(first)
            self.assertEqual(first["to"], "scout")
            self.assertTrue(first["task_id"].startswith("SCOUT-"))
            self.assertIn("never publish", first["instruction"])
            agy_ctl.complete_command(agy_ctl.pop_next_pending_command("scout"), "done")
            self.assertIsNone(scout.dispatch(now=noon, cfg=cfg))  # interval not elapsed
            self.assertIsNone(scout.dispatch(now=noon, cfg=dict(cfg, enabled=False)))

    def test_freellm_gateway_is_fallback_only_and_skipped_when_down(self):
        from unittest import mock
        cfg = account_pool.load_config()
        gw = account_pool.accounts_by_id(cfg)["freellm"]
        self.assertTrue(account_pool.is_gateway(gw))
        for role in ("lead", "security", "director", "scout", "qa", "devops", "frontend", "backend"):
            uses = [r["use"] for r in cfg["routing"][role]]
            self.assertIn("freellm", uses)
            self.assertNotEqual(uses[0], "freellm")  # best models stay first
        state = {"inflight": {}, "lastUsed": {}, "cooldowns": {}, "quota": {}, "stats": {}}
        with mock.patch.object(account_pool, "gateway_up", return_value=False):
            ids = [c["account"]["id"] for c in account_pool.plan_candidates("qa", cfg=cfg, state=state)]
            self.assertNotIn("freellm", ids)
        with mock.patch.object(account_pool, "gateway_up", return_value=True):
            ids = [c["account"]["id"] for c in account_pool.plan_candidates("qa", cfg=cfg, state=state)]
            self.assertIn("freellm", ids)
            self.assertLess(ids.index("gemini-paid"), ids.index("freellm"))
            # Director's sonnet/opus override never expands to the gateway.
            dids = [c["account"]["id"] for c in account_pool.plan_candidates("director", model_override="opus", cfg=cfg, state=state)]
            self.assertNotIn("claude", dids)
        with mock.patch.dict(os.environ, {"FREELLMAPI_KEY": "test-key", "ANTHROPIC_API_KEY": "sk-should-not-leak"}), \
                mock.patch.object(account_pool, "gateway_meter_url", return_value=None):
            env = account_pool.env_for_account(gw, role="qa")
            self.assertEqual(env["ANTHROPIC_BASE_URL"], "http://127.0.0.1:31415")  # meter down: straight to the gateway
            self.assertEqual(env["ANTHROPIC_CUSTOM_HEADERS"], "X-Ajans-Role: qa")
            self.assertEqual(env["ANTHROPIC_AUTH_TOKEN"], "test-key")
            self.assertNotIn("ANTHROPIC_API_KEY", env)
            plain = account_pool.env_for_account(next(a for a in cfg["accounts"] if a["id"] == "claude"))
            self.assertNotEqual(plain.get("ANTHROPIC_BASE_URL"), "http://127.0.0.1:31415")
            self.assertNotEqual(plain.get("ANTHROPIC_AUTH_TOKEN"), "test-key")
        with mock.patch.dict(os.environ, {"FREELLMAPI_KEY": ""}):
            self.assertFalse(account_pool.gateway_up(gw))
        self.assertIsNone(account_pool.fetch_quota(gw))

    def test_effort_spreads_work_over_all_gemini_accounts(self):
        import time as _t
        cfg = {"accounts": [
            {"id": "paid-a", "kind": "agy", "plan": "paid", "maxConcurrent": 3},
            {"id": "paid-b", "kind": "agy", "plan": "paid", "maxConcurrent": 3},
            {"id": "free-a", "kind": "agy", "plan": "free", "maxConcurrent": 1, "modelPrefixes": ["gemini-4-hydrogen"]},
            {"id": "free-b", "kind": "agy", "plan": "free", "maxConcurrent": 1, "modelPrefixes": ["gemini-4-hydrogen"]}],
            "routing": {"backend": [{"use": "plan:paid", "model": "gemini-4-neon-high"},
                                    {"use": "plan:paid", "model": "gemini-4-hydrogen-medium"},
                                    {"use": "plan:free", "model": "gemini-4-hydrogen-high"},
                                    {"use": "plan:free", "model": "gemini-4-hydrogen-medium"}]}}
        q = lambda r5: {"fetchedAt": _t.time(), "groups": {"gemini": {"5h": {"remaining": r5}, "weekly": {"remaining": 0.9}}}}
        state = {"inflight": {"paid-a": {"1": 1}}, "quota": {"paid-a": q(0.9), "paid-b": q(0.2), "free-a": q(0.8), "free-b": q(0.7)}}
        std = account_pool.plan_candidates("backend", cfg=cfg, state=state, effort="standard")
        lead4 = [(c["account"]["id"], c["model"]) for c in std[:4]]
        # Idle accounts first, highest 5-hour quota first; each with its own best model.
        self.assertEqual(lead4, [("free-a", "gemini-4-hydrogen-high"), ("free-b", "gemini-4-hydrogen-high"),
                                 ("paid-b", "gemini-4-neon-high"), ("paid-a", "gemini-4-neon-high")])
        heavy = account_pool.plan_candidates("backend", cfg=cfg, state=state, effort="heavy")
        self.assertEqual(heavy[0]["model"], "gemini-4-neon-high")  # best model first
        light = account_pool.plan_candidates("backend", cfg=cfg, state=state, effort="light")
        self.assertEqual({c["model"] for c in light[:4]}, {"gemini-4-hydrogen-medium", "gemini-4-hydrogen-high"})
        self.assertEqual(account_pool.plan_candidates("backend", cfg=cfg, state=state)[0]["account"]["id"], "free-a")
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(agy_ctl, "COMMANDS_DIR", os.path.join(tmp, "commands")), \
                mock.patch.object(agy_ctl, "REPORTS_DIR", os.path.join(tmp, "commands", "reports")), \
                mock.patch.object(agy_ctl, "REQUESTS_DIR", os.path.join(tmp, "requests")):
            self.assertEqual(agy_ctl.dispatch_command("backend", "x", task_id="T-1", effort="light")["effort"], "light")
            self.assertEqual(agy_ctl.dispatch_command("backend", "x", task_id="T-2", effort="max")["effort"], "")

    def test_logged_out_agy_is_stopped_and_gateway_uses_pinned_slots(self):
        from unittest import mock
        import stat
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.object(account_pool, "AGY_LOGIN_TABS_PATH", os.path.join(home, "tabs.json")), \
                mock.patch.object(account_pool, "_network_up", return_value=True):
            logdir = os.path.join(home, ".gemini", "antigravity-cli", "log")
            os.makedirs(logdir)
            fake = os.path.join(home, "agy")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\necho 'I Print mode: triggering interactive OAuth' > \"$HOME/.gemini/antigravity-cli/log/cli-x.log\"\nsleep 30\n")
            os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
            t0 = time.time()
            rc, out, err, needs_login = account_pool.run_agy_guarded([fake], {"HOME": home, "PATH": "/usr/bin:/bin"}, 25)
            self.assertTrue(needs_login)
            self.assertLess(time.time() - t0, 10)  # stopped at once, not after the 30 s wait
            self.assertEqual(account_pool.classify_failure("agy", err)[0], "needs_login")
            # A later sign-in (even from a Terminal that was closed early) unparks the account.
            st_path = os.path.join(home, "state.json")
            acc = {"id": "p1", "kind": "agy", "plan": "paid", "home": home}
            with mock.patch.object(account_pool, "env_for_account", return_value={"HOME": home}):
                account_pool.set_cooldown("p1", None, "needs_login", 3600, state_path=st_path)
                self.assertEqual(account_pool.unpark_signed_in_accounts({"accounts": [acc]}, state_path=st_path), [])
                time.sleep(1.1)
                with open(os.path.join(logdir, "cli-y.log"), "w") as f:
                    f.write("I unifiedOAuth: authenticated successfully (awaiting plan selection)\n")
                self.assertEqual(account_pool.unpark_signed_in_accounts({"accounts": [acc]}, state_path=st_path), ["p1"])
        # A login that only failed to refresh (no network, keychain timeout) must not park the account for days.
        with tempfile.TemporaryDirectory() as home, \
                mock.patch.object(account_pool, "AGY_LOGIN_TABS_PATH", os.path.join(home, "tabs.json")), \
                mock.patch.object(account_pool, "_network_up", return_value=True):
            os.makedirs(os.path.join(home, ".gemini", "antigravity-cli", "log"))
            fake = os.path.join(home, "agy")
            with open(fake, "w") as f:
                f.write("#!/bin/sh\nprintf 'W token refresh failed due to network error: lookup oauth2.googleapis.com: no such host\\n"
                        "I Print mode: triggering interactive OAuth\\n' > \"$HOME/.gemini/antigravity-cli/log/cli-x.log\"\nsleep 30\n")
            os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
            rc, out, err, needs_login = account_pool.run_agy_guarded([fake], {"HOME": home, "PATH": "/usr/bin:/bin"}, 25)
            self.assertFalse(needs_login)
            self.assertEqual(account_pool.classify_failure("agy", err), ("auth_transient", "account"))
            self.assertEqual(account_pool.cooldown_seconds_for("auth_transient", "", {}), 600)
        gw = {"id": "freellm", "kind": "claude_cli", "plan": "gateway",
              "gateway": {"baseUrl": "http://127.0.0.1:31415", "keyEnv": "X", "meterPort": 31416,
                          "slots": {"opus": "claude-opus-4-5", "sonnet": "claude-sonnet-4-5"}}}
        with mock.patch.object(account_pool, "gateway_meter_url", return_value="http://127.0.0.1:31416"):
            env = json.loads(account_pool.claude_settings_override(gw, role="qa", config={"accounts": [gw]}))["env"]
        self.assertEqual(env["ANTHROPIC_DEFAULT_OPUS_MODEL"], "claude-opus-4-5")
        self.assertEqual(env["ANTHROPIC_MODEL"], "claude-sonnet-4-5")

    def test_dashboard_config_edits_add_account_and_reorder_routing(self):
        import shutil
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            cfgp = os.path.join(tmp, "accounts.json")
            shutil.copy(account_pool.CONFIG_PATH, cfgp)
            before = json.load(open(cfgp))
            acc = account_pool.add_gemini_account("plus", config_path=cfgp)
            self.assertTrue(acc["id"].startswith("gemini-plus-"))
            self.assertEqual((acc["plan"], acc["enabled"]), ("paid", False))
            free = account_pool.add_gemini_account("free", config_path=cfgp)
            self.assertEqual(free["modelPrefixes"], ["gemini-helium", "gemini-4-hydrogen"])
            plus = account_pool.GEMINI_PLANS["plus"]
            self.assertEqual(plus.get("modelPrefixes"), ["gemini-helium", "gemini-4-hydrogen"])
            self.assertTrue(account_pool.set_account_enabled(free["id"], True, config_path=cfgp)["enabled"])
            with self.assertRaises(ValueError):
                account_pool.add_gemini_account("ultra", config_path=cfgp)
            role = "qa"
            orig = before["routing"][role]
            rules = account_pool.edit_routing(role, "down", index=0, config_path=cfgp)
            self.assertEqual(rules[1], orig[0])
            rules = account_pool.edit_routing(role, "add", use="freellm", model="sonnet", index=0, config_path=cfgp)
            self.assertEqual(rules[0], {"use": "freellm", "model": "sonnet"})
            rules = account_pool.edit_routing(role, "remove", index=0, config_path=cfgp)
            self.assertEqual(len(rules), len(orig))
            with self.assertRaises(ValueError):
                account_pool.edit_routing(role, "add", use="nobody", model="x", config_path=cfgp)
            after = json.load(open(cfgp))
            self.assertEqual(len(after["accounts"]), len(before["accounts"]) + 2)
            # New accounts turn on once signed in; a second login to the same Google account stays off.
            pro = account_pool.add_gemini_account("pro", config_path=cfgp)
            dup = account_pool.add_gemini_account("pro", config_path=cfgp)
            first_enabled = next(x["id"] for x in after["accounts"] if x.get("kind") == "agy" and x.get("enabled", True)
                                 and not x.get("pendingLogin"))
            emails = {pro["id"]: "new@x.test", dup["id"]: "same@x.test", first_enabled: "same@x.test"}
            with mock.patch.object(account_pool, "agy_profile_email", side_effect=lambda acc: emails.get(acc["id"])):
                res = account_pool.activate_signed_in_accounts(config_path=cfgp)
            self.assertIn(pro["id"], res["enabled"])
            self.assertEqual(res["duplicate"].get(dup["id"]), first_enabled)
            final = {x["id"]: x for x in json.load(open(cfgp))["accounts"]}
            self.assertTrue(final[pro["id"]]["enabled"])
            self.assertNotIn("pendingLogin", final[pro["id"]])
            self.assertFalse(final[dup["id"]]["enabled"])

    def test_freellm_meter_records_routed_model_and_overrides_user_settings(self):
        from unittest import mock
        import tempfile
        import freellm_meter
        with tempfile.TemporaryDirectory() as t:
            with mock.patch.object(freellm_meter, "LIVE_PATH", os.path.join(t, "live.json")):
                freellm_meter.record("/v1/messages", "auto", "qa", 200, {
                    "X-Routed-Via": "kilo/nvidia/nemotron-x:free", "X-Fallback-Attempts": "2",
                    "X-RateLimit-Limit": "120", "X-RateLimit-Remaining": "117", "X-RateLimit-Reset": "1797090720"}, now=100.0)
                live = json.load(open(os.path.join(t, "live.json")))
            self.assertEqual(live["last"]["model"], "nvidia/nemotron-x:free")
            self.assertEqual(live["last"]["platform"], "kilo")
            self.assertEqual(live["byRole"]["qa"]["fallbacks"], 2)
            self.assertEqual(live["rateLimit"]["remaining"], 117)
            self.assertNotIn("Authorization", json.dumps(live))
            # User settings that point Claude Code at the gateway are overridden through the meter, with the role.
            cfg = {"accounts": [{"id": "freellm", "kind": "claude_cli", "plan": "gateway",
                                 "gateway": {"baseUrl": "http://127.0.0.1:31415", "keyEnv": "X", "meterPort": 31416}},
                                {"id": "claude", "kind": "claude_cli", "plan": "paid"}]}
            os.makedirs(os.path.join(t, ".claude"))
            with open(os.path.join(t, ".claude", "settings.json"), "w") as f:
                json.dump({"env": {"ANTHROPIC_BASE_URL": "http://127.0.0.1:31415"}}, f)
            with mock.patch.object(account_pool, "gateway_meter_url", return_value="http://127.0.0.1:31416"):
                over = account_pool.claude_settings_override(cfg["accounts"][1], role="lead", env={"HOME": t}, config=cfg)
                self.assertEqual(json.loads(over)["env"], {"ANTHROPIC_BASE_URL": "http://127.0.0.1:31416",
                                                           "ANTHROPIC_CUSTOM_HEADERS": "X-Ajans-Role: lead"})
                with open(os.path.join(t, ".claude", "settings.json"), "w") as f:
                    json.dump({}, f)  # real Claude subscription: left alone
                self.assertIsNone(account_pool.claude_settings_override(cfg["accounts"][1], env={"HOME": t}, config=cfg))
                self.assertIsNotNone(account_pool.claude_settings_override(cfg["accounts"][0], env={"HOME": t}, config=cfg))

    def test_heavy_slot_serializes_simulator_and_remotion(self):
        import heavy_lock
        self.assertTrue(heavy_lock.is_heavy("xcrun", ["simctl", "boot", "ABC"]))
        self.assertFalse(heavy_lock.is_heavy("xcrun", ["simctl", "io", "booted", "screenshot", "a.png"]))
        self.assertTrue(heavy_lock.is_heavy("xcrun", ["xcodebuild", "build"]))
        self.assertTrue(heavy_lock.is_heavy("npx", ["remotion", "render", "src/index.ts", "X", "o.mp4"]))
        self.assertTrue(os.access(os.path.join(ENGINE_DIR, "shims", "xcrun"), os.X_OK))
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "package.json"), "w", encoding="utf-8") as pf:
                json.dump({"scripts": {"render": "remotion render src/index.ts Main out.mp4"}}, pf)
            cwd = os.getcwd()
            try:
                os.chdir(d)
                self.assertTrue(heavy_lock.is_heavy("npm", ["run", "render"]))
            finally:
                os.chdir(cwd)

    def test_orchestrator_and_helium_models_and_3p_quota_groups(self):
        from agy_client import AGY_KNOWN_MODELS
        # 1. All Orchestrator & Helium CLI IDs must be registered in AGY_KNOWN_MODELS
        for m in (
            "gemini-pro-orchestrator-neon",
            "gemini-pro-orchestrator",
            "gemini-helium-xhigh",
            "gemini-helium-high",
            "gemini-helium-medium",
            "gemini-helium-low",
        ):
            self.assertIn(m, AGY_KNOWN_MODELS)
            self.assertEqual(worker.infer_provider_from_model(m), "agy", m)
            self.assertEqual(account_pool.model_kind(m), "agy", m)
            self.assertEqual(account_pool.model_group(m), "gemini", m)

        # 2. Normalization aliases (including Orchestrator Neon/Carbon & Helium/Hellium variants)
        self.assertEqual(normalize_model("orchestrator"), "gemini-pro-orchestrator")
        self.assertEqual(normalize_model("orchestrator-carbon"), "gemini-pro-orchestrator")
        self.assertEqual(normalize_model("Orchestrator (Carbon)"), "gemini-pro-orchestrator")
        self.assertEqual(normalize_model("orchestrator-neon"), "gemini-pro-orchestrator-neon")
        self.assertEqual(normalize_model("Orchestrator (Neon)"), "gemini-pro-orchestrator-neon")
        self.assertEqual(normalize_model("helium"), "gemini-helium-high")
        self.assertEqual(normalize_model("hellium"), "gemini-helium-high")
        self.assertEqual(normalize_model("gemini-4-helium-xhigh"), "gemini-helium-xhigh")
        self.assertEqual(normalize_model("hellium-medium"), "gemini-helium-medium")
        self.assertEqual(normalize_model("Gemini Helium (Low)"), "gemini-helium-low")
        # AGY Claude 5.5 models must remain AGY models and draw from '3p' quota (never 'gemini' or 'claude_cli')
        self.assertEqual(normalize_model("claude-opus-5-5-high"), "claude-opus-5-5-high")
        self.assertEqual(normalize_model("claude-sonnet-5-5-high"), "claude-sonnet-5-5-high")
        self.assertEqual(account_pool.model_kind("claude-opus-5-5-high"), "agy")
        self.assertEqual(account_pool.model_group("claude-opus-5-5-high"), "3p")
        self.assertEqual(account_pool.model_group("claude-sonnet-5-5-high"), "3p")

        # 3. Effort='light' recognizes Helium as a fast execution model
        self.assertTrue(account_pool.is_light_model({"id": "gemini-free-1", "kind": "agy"}, "gemini-helium-high"))

        # 4. Live config/accounts.json routes Orchestrator on paid accounts and Helium on both paid & free accounts
        cfg = account_pool.load_config()
        free_accts = [a for a in cfg["accounts"] if a.get("kind") == "agy" and a.get("plan") == "free"]
        self.assertTrue(free_accts)
        for fa in free_accts:
            self.assertIn("gemini-helium", fa.get("modelPrefixes", []), fa["id"])
            self.assertIn("gemini-4-hydrogen", fa.get("modelPrefixes", []), fa["id"])

        all_routed_models = {r["model"] for rules in cfg["routing"].values() for r in rules}
        self.assertIn("gemini-pro-orchestrator-neon", all_routed_models)
        self.assertIn("gemini-pro-orchestrator", all_routed_models)
        self.assertIn("gemini-helium-high", all_routed_models)

        # Free accounts must be eligible for Helium rules, but never for paid-only Orchestrator rules
        st = {"inflight": {}, "lastUsed": {}, "cooldowns": {}, "quota": {}, "stats": {}}
        fe_cands = account_pool.plan_candidates("frontend", cfg=cfg, state=st, effort="heavy")
        paid_models = [c["model"] for c in fe_cands if c["account"]["plan"] == "paid"]
        free_models = [c["model"] for c in fe_cands if c["account"]["plan"] == "free"]
        self.assertIn("gemini-pro-orchestrator-neon", paid_models)
        self.assertIn("gemini-helium-high", free_models)
        self.assertNotIn("gemini-pro-orchestrator-neon", free_models)
        self.assertNotIn("gemini-pro-orchestrator", free_models)

        # 5. Dashboard UI & server.js expose Orchestrator and Helium cleanly as AGY models
        with open(os.path.join(PROJECT_ROOT, "dashboard", "public", "index.html"), encoding="utf-8") as f:
            ui = f.read()
        for m in ("gemini-pro-orchestrator-neon", "gemini-pro-orchestrator", "gemini-helium-xhigh", "gemini-helium-high", "gemini-helium-medium", "gemini-helium-low"):
            self.assertIn(m, ui)
        with open(os.path.join(PROJECT_ROOT, "dashboard", "server.js"), encoding="utf-8") as f:
            srv = f.read()
        self.assertIn("gemini-helium-", srv)
        self.assertIn("gemini-pro-orchestrator", srv)

        # 6. CLI `account_pool.py route <role>` prints human route list (not shadowed by 4-arg edit subcommand)
        import subprocess
        out = subprocess.run([sys.executable, os.path.join(ENGINE_DIR, "account_pool.py"), "route", "lead"],
                             capture_output=True, text=True, timeout=15)
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertNotIn('"ok": false', out.stdout)

    def test_freellm_gateway_never_parks_7_days_and_auto_unparks_when_up(self):
        from unittest import mock
        # Upstream provider key error on a gateway must be transient ('error'), never 7-day 'needs_login'
        self.assertEqual(account_pool.classify_failure("claude_cli", "Error: invalid api key", is_gw=True), ("error", None))
        self.assertEqual(account_pool.classify_failure("claude_cli", "Error: invalid api key", is_gw=False)[0], "needs_login")
        with tempfile.TemporaryDirectory() as tmp:
            sp = os.path.join(tmp, "state.json")
            gw = {"id": "freellm", "kind": "claude_cli", "plan": "gateway", "enabled": True,
                  "gateway": {"baseUrl": "http://127.0.0.1:31415", "keyEnv": "FREELLMAPI_KEY"}}
            cfg = {"accounts": [gw], "routing": {"qa": [{"use": "freellm", "model": "opus"}]}}
            account_pool.set_cooldown("freellm", None, "needs_login", 604800, state_path=sp)
            with mock.patch.object(account_pool, "gateway_up", return_value=True):
                freed = account_pool.unpark_signed_in_accounts(cfg, state_path=sp)
                self.assertEqual(freed, ["freellm"])
                st = account_pool.read_state(sp)
                cands = account_pool.plan_candidates("qa", cfg=cfg, state=st)
                self.assertEqual(len(cands), 1)
                self.assertEqual(cands[0]["account"]["id"], "freellm")

    def test_reels_studio_v2_draft_edit_stage_and_render_flow(self):
        import subprocess
        import reels_studio
        with _TempMarketingEnv() as t:
            orig_rs = (reels_studio.PROJECT_ROOT, reels_studio.PREVIEWS_DIR, reels_studio.REMOTION_PUBLIC_DIR)
            reels_studio.PROJECT_ROOT = t
            reels_studio.PREVIEWS_DIR = os.path.join(t, "collaboration", "media", "previews")
            reels_studio.REMOTION_PUBLIC_DIR = os.path.join(t, "remotion_public")
            try:
                # 1. Instant 0-quota draft creates valid Turkish 9:16 script + pipeline item immediately
                draft = reels_studio.create_instant_draft("Alsancak akşam fırın sürpriz paketi", style="pixel", duration=16)
                self.assertTrue(draft["ok"], draft)
                item_id = draft["id"]
                self.assertEqual(draft["status"], "AWAITING_SCRIPT_APPROVAL")

                # 2. Load & inline-edit script scenes, theme, and CTA
                loaded = reels_studio.get_script(item_id)
                self.assertTrue(loaded["ok"])
                self.assertEqual(loaded["script"]["style"], "pixel")
                self.assertGreaterEqual(len(loaded["script"]["scenes"]), 4)

                edited_scenes = list(loaded["script"]["scenes"])
                edited_scenes[0] = dict(edited_scenes[0], on_screen="1 fiyatına 3 sıcak lezzet", duration=4, badge="%60 indirim")
                saved = reels_studio.save_script(item_id, {
                    "title": "Alsancak Akşam Fırın Paketi",
                    "style": "spotlight",
                    "cta": "Zeytin'den Ayırt",
                    "scenes": edited_scenes,
                })
                self.assertTrue(saved["ok"], saved)
                reloaded = reels_studio.get_script(item_id)
                self.assertEqual(reloaded["script"]["title"], "Alsancak Akşam Fırın Paketi")
                self.assertEqual(reloaded["script"]["style"], "spotlight")
                self.assertEqual(reloaded["script"]["scenes"][0]["badge"], "%60 indirim")

                # 3. Stage Remotion props for UniversalReel.tsx
                cdir = saved["campaignDirAbs"]
                props_info = reels_studio.stage_remotion_props(cdir, reloaded["script"])
                self.assertTrue(os.path.exists(props_info["propsPath"]))
                props_doc = _load(props_info["propsPath"])
                self.assertEqual(props_doc["theme"], "spotlight")
                self.assertEqual(props_doc["cta"], "Zeytin'den Ayırt")
                self.assertEqual(props_doc["scenes"][0]["onScreen"], "1 fiyatına 3 sıcak lezzet")

                # 4. Orchestrator & Helium models are accepted by media_actions.js and video_script.py
                vs = __import__("video_script")
                self.assertEqual(vs.normalize_model("gemini-pro-orchestrator-neon"), "gemini-pro-orchestrator-neon")
                self.assertEqual(vs.normalize_model("gemini-helium-high"), "gemini-helium-high")
                self.assertEqual(vs.normalize_model("auto"), "auto")
                self.assertEqual(vs.normalize_model("gpt-9"), "sonnet")
            finally:
                (reels_studio.PROJECT_ROOT, reels_studio.PREVIEWS_DIR, reels_studio.REMOTION_PUBLIC_DIR) = orig_rs

        js = ("const m=require(process.argv[1]);console.log(JSON.stringify(["
              "m.mediaActionCommand({action:'approve_script',id:'MKT-1-VID',model:'gemini-pro-orchestrator-neon'}),"
              "m.mediaActionCommand({action:'fast_render',id:'MKT-1-VID'}),"
              "m.mediaActionCommand({action:'instant_draft',brief:'Alsancak fırın paketi',style:'pixel'})]))")
        out = subprocess.run(["node", "-e", js, os.path.join(PROJECT_ROOT, "dashboard", "media_actions.js")],
                             capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        cmd_orch, cmd_fast, cmd_draft = json.loads(out.stdout)
        self.assertIn('approve "MKT-1-VID" "gemini-pro-orchestrator-neon"', cmd_orch)
        self.assertIn("reels_studio.py", cmd_fast)
        self.assertIn("reels_studio.py", cmd_draft)

        # 5. Verify tracked UniversalReel template & Mobile Reels Studio UI (no retired Firefly selector)
        with open(os.path.join(ENGINE_DIR, "remotion_templates", "UniversalReel.tsx"), encoding="utf-8") as f:
            self.assertIn("export const UniversalReel", f.read())
        with open(os.path.join(PROJECT_ROOT, "dashboard", "public", "mobile.html"), encoding="utf-8") as f:
            mob = f.read()
        self.assertIn("Reels Studio", mob)
        self.assertNotIn("T1 Firefly Video", mob)

    def test_earliest_weekly_quota_reset_accounts_prioritized_in_order(self):
        from datetime import datetime, timezone
        from unittest import mock

        now = time.time()
        iso = lambda dt_s: datetime.fromtimestamp(now + dt_s, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        mk_q = lambda rem_w, rst_s, rem_5h=0.9, fetched_offset=-60: {
            "fetchedAt": now + fetched_offset,
            "groups": {
                "gemini": {
                    "weekly": {"remaining": rem_w, "resetAt": iso(rst_s)},
                    "5h": {"remaining": rem_5h, "resetAt": iso(7200)},
                }
            },
        }
        cfg = {
            "accounts": [
                {"id": "paid-late", "kind": "agy", "plan": "paid", "maxConcurrent": 3, "enabled": True},
                {"id": "paid-soon", "kind": "agy", "plan": "paid", "maxConcurrent": 2, "enabled": True},
                {"id": "free-mid", "kind": "agy", "plan": "free", "maxConcurrent": 1, "enabled": True,
                 "modelPrefixes": ["gemini-helium", "gemini-4-hydrogen"]},
                {"id": "free-soonest", "kind": "agy", "plan": "free", "maxConcurrent": 1, "enabled": True,
                 "modelPrefixes": ["gemini-helium", "gemini-4-hydrogen"]},
                {"id": "free-empty", "kind": "agy", "plan": "free", "maxConcurrent": 1, "enabled": True,
                 "modelPrefixes": ["gemini-helium", "gemini-4-hydrogen"]},
                {"id": "freellm", "kind": "claude_cli", "plan": "gateway", "maxConcurrent": 2, "enabled": True,
                 "gateway": {"baseUrl": "http://127.0.0.1:31415", "keyEnv": "FREELLMAPI_KEY"}},
            ],
            "routing": {
                "backend": [
                    {"use": "plan:paid", "model": "gemini-pro-orchestrator-neon"},
                    {"use": "plan:paid", "model": "gemini-helium-high"},
                    {"use": "freellm", "model": "opus"},
                    {"use": "plan:free", "model": "gemini-helium-high"},
                ],
                "lead": [
                    {"use": "plan:paid", "model": "gemini-pro-orchestrator-neon"},
                    {"use": "plan:free", "model": "gemini-helium-xhigh"},
                ],
            },
        }
        state = {
            "inflight": {},
            "lastUsed": {},
            "cooldowns": {},
            "quota": {
                "paid-late": mk_q(0.85, 5 * 86400, rem_5h=1.0),       # resets in 5 days
                "paid-soon": mk_q(0.25, 1.5 * 86400, rem_5h=0.5),     # resets in 1.5 days
                "free-mid": mk_q(0.40, 3 * 86400, rem_5h=0.9),        # resets in 3 days
                "free-soonest": mk_q(0.15, 6 * 3600, rem_5h=0.4),     # resets in 6 hours (soonest!)
                "free-empty": mk_q(0.0, 2 * 3600, rem_5h=1.0),        # 0% left -> skipped until reset
            },
        }

        with mock.patch.object(account_pool, "gateway_up", return_value=True):
            # 1. Standard effort: strict earliest-weekly-reset order across all usable accounts, gateway last
            std = account_pool.plan_candidates("backend", cfg=cfg, state=state, effort="standard")
            lead_ids = [c["account"]["id"] for c in std[:5]]
            self.assertNotIn("free-empty", [c["account"]["id"] for c in std])
            self.assertEqual(lead_ids, ["free-soonest", "paid-soon", "free-mid", "paid-late", "freellm"])

            # 2. Heavy effort (Leo): keeps paid tier first, ordered by earliest weekly reset within each tier
            heavy = account_pool.plan_candidates("lead", cfg=cfg, state=state, effort="heavy")
            self.assertEqual([c["account"]["id"] for c in heavy], ["paid-soon", "paid-late", "free-soonest", "free-mid"])

            # 3. claim_candidate respects earliest-weekly-reset order (does NOT jump to paid-late prio=0)
            with tempfile.TemporaryDirectory() as tmp:
                sp = os.path.join(tmp, "state.json")
                with open(sp, "w", encoding="utf-8") as f:
                    json.dump(state, f)
                first_claim = account_pool.claim_candidate(std, state_path=sp)
                self.assertEqual(first_claim["account"]["id"], "free-soonest")
                # free-soonest (maxConcurrent=1) is now saturated -> next claim goes to paid-soon (1.5d)
                second_claim = account_pool.claim_candidate(std, state_path=sp)
                self.assertEqual(second_claim["account"]["id"], "paid-soon")

            # 4. Once free-empty's reset moment passes (fetchedAt < resetAt <= now), it unblocks at end of 7-day cycle
            state["quota"]["free-empty"] = mk_q(0.0, -30, rem_5h=1.0, fetched_offset=-300)
            after_reset = account_pool.plan_candidates("lead", cfg=cfg, state=state, effort="heavy")
            free_order = [c["account"]["id"] for c in after_reset if c["account"]["plan"] == "free"]
            self.assertEqual(free_order, ["free-soonest", "free-mid", "free-empty"])


if __name__ == "__main__":
    print("🧪 Running AJANS Multi-AI Engine Unit Tests...")
    unittest.main(verbosity=2)
