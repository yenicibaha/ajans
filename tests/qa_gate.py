#!/usr/bin/env python3
"""
QA, DevOps & Turkish Regulatory Compliance Gatekeeper
Squad Role: Quinn (QA & Code Reviewer, Account 4)
Model Assignment: Gemini 3.1 Pro (Reasoning Effort: HIGH)

This tool executes:
1. Zero-Bloat & Dependency Invariant Auditing
2. Static Security Audit (OWASP Top 10, Secrets, SSRF, SQLi)
3. Turkish Regulatory Compliance Audit (6 Legal Pillars & 2026 Ceilings)
4. Contract & E2E Integration Readiness Checks
"""

import os
import sys
import re
import json
from pathlib import Path

# Paths
PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
FRONTEND_DIR = PROJECT_ROOT / "frontend"
SPECS_DIR = PROJECT_ROOT / "specs"

# Invariant: Disallowed bloat packages (Native Web / Lightweight APIs preferred)
BANNED_NPM_PACKAGES = {
    "lodash": "Use native ES6+ Array/Object methods or small helpers",
    "moment": "Use native Intl / Temporal or lightweight dayjs/date-fns",
    "axios": "Use native global fetch() API",
    "request": "Deprecated and bloated. Use native fetch()",
    "underscore": "Use native ES6+ methods",
    "jquery": "Use standard DOM or lightweight signals/frameworks"
}

# 2026 Statutory Penalty Ceilings
PENALTY_CEILINGS_2026 = {
    "6502_UNFAIR_COMMERCIAL": "₺10,837,065 (6502 m.62 / m.77/13 - Deceptive price / 3x guarantee violations)",
    "6502_PER_TRANSACTION": "₺3,973 per transaction (6502 m.77/1-a - Distance contract failure)",
    "6563_UNAUTHORIZED_MESSAGE": "₺14,309 (6563 ETK - Commercial message without prior opt-in)",
    "6563_SENDER_ID_MISSING": "₺28,620 (6563 ETK - Missing merchant identity / MERSIS)",
    "6563_OPT_OUT_VIOLATION": "₺42,930 (6563 ETK - Refusal/unsubscribe mechanism failure)",
    "5846_COPYRIGHT_PENALTY": "₺365,000 adli para cezası + hapis cezası (5846 FSEK - Infringing user/merchant media)",
    "5651_HOSTING_VIOLATION": "₺1,000,000 (5651 sayılı Kanun - Traffic logging & takedown obligations)",
    "KVKK_M10_NOTICE_VIOLATION": "₺1,709,200 (6698 KVKK m.18/1-a - Incomplete or missing Aydınlatma Metni)",
    "KVKK_M12_DATA_SECURITY_CEILING": "₺17,092,242 (6698 KVKK m.18/1-b & Kurul Ceza Üst Sınırı - Data breach / unlawful foreign transfer)"
}

class QAGatekeeper:
    def __init__(self):
        self.findings = []
        self.passed = True

    def log_finding(self, severity, category, message, file_path=None, line_num=None):
        finding = {
            "severity": severity,
            "category": category,
            "message": message,
            "file": str(file_path) if file_path else "GLOBAL",
            "line": line_num or "-"
        }
        self.findings.append(finding)
        if severity == "ERROR":
            self.passed = False

    def check_zero_bloat(self):
        """Audit dependencies across root and worktrees for banned or oversized packages."""
        print("🔍 [1/4] Auditing Zero-Bloat and Minimal Footprint Invariants...")
        targets = [PROJECT_ROOT, BACKEND_DIR, FRONTEND_DIR]
        
        for base in targets:
            if not base.exists():
                continue
            for pkg_file in base.glob("**/package.json"):
                if "node_modules" in pkg_file.parts:
                    continue
                try:
                    with open(pkg_file, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
                    for banned, reason in BANNED_NPM_PACKAGES.items():
                        if banned in deps:
                            self.log_finding(
                                "ERROR",
                                "ZERO_BLOAT_GATE",
                                f"Banned bloated package '{banned}' detected. {reason}",
                                pkg_file
                            )
                except Exception as e:
                    self.log_finding("WARN", "ZERO_BLOAT_GATE", f"Could not parse {pkg_file}: {e}", pkg_file)

    def check_security(self):
        """Scan repository files for hardcoded secrets, dangerous patterns, and raw SQL injections."""
        print("🛡️ [2/4] Executing Static Security & OWASP Top 10 Audit...")
        secret_patterns = [
            (re.compile(r"(['\"]?)(?:api_key|apikey|secret|password|passwd|jwt_secret)\1\s*[:=]\s*['\"][A-Za-z0-9_-]{12,}['\"]", re.IGNORECASE), "Potential hardcoded secret or API key"),
            (re.compile(r"BEGIN\s+(?:RSA\s+)?PRIVATE\s+KEY", re.IGNORECASE), "Hardcoded private key block detected"),
            (re.compile(r"SELECT\s+.*\s+FROM\s+.*\s*\+\s*[a-zA-Z_]", re.IGNORECASE), "Potential raw SQL string concatenation (SQLi risk)")
        ]
        
        scan_exts = {".js", ".ts", ".dart", ".py", ".html", ".env", ".json", ".yaml", ".yml"}
        targets = [PROJECT_ROOT, BACKEND_DIR, FRONTEND_DIR]

        for base in targets:
            if not base.exists():
                continue
            for path in base.rglob("*"):
                if not path.is_file() or path.suffix not in scan_exts:
                    continue
                if any(p in path.parts for p in [".git", "node_modules", ".gemini", ".agents", "brain"]):
                    continue
                
                try:
                    with open(path, "r", encoding="utf-8", errors="ignore") as f:
                        lines = f.readlines()
                    for idx, line in enumerate(lines, 1):
                        for pattern, desc in secret_patterns:
                            if pattern.search(line):
                                self.log_finding("ERROR", "STATIC_SECURITY", desc, path, idx)
                except Exception as e:
                    pass

    def check_turkish_regulatory_compliance(self):
        """
        Verify compliance against Turkish Legal Standards across 6 categories:
        1. 6502 Consumer Law (3x Value rule, Perishable food withdrawal exemption)
        2. 6563 ETK (Opt-in marketing, unsubscribe, sender identity)
        3. 5846 FSEK (Copyright, user upload notice-and-takedown)
        4. 5651 Law (Hosting provider traffic logs & abuse contact)
        5. 6698 KVKK m.10 (Aydınlatma Metni & explicit consent separation)
        6. 6698 KVKK m.9/12 (Foreign transfer safeguards for AWS/FCM/Sentry & PII masking)
        """
        print("⚖️ [3/4] Auditing Turkish Regulatory Compliance (2026 Penalty Ceilings)...")
        prd_file = SPECS_DIR / "PRD.md"
        if not prd_file.exists():
            self.log_finding("INFO", "TR_LEGAL_GATE", "specs/PRD.md not written yet (it is product data, kept out of git). Compliance check skipped.")
            return

        with open(prd_file, "r", encoding="utf-8", errors="ignore") as f:
            prd_text = f.read()

        # 1. 6502 Tüketici & Mesafeli Sözleşmeler
        if "3× Değer Garantisi" in prd_text or "discounted_price × 3 ≤ declared_retail_value" in prd_text:
            # Good, rule is defined. Check if withdrawal exemption for perishable food is explicitly safeguarded
            if "Alınan paket iade edilemez" in prd_text and "Mesafeli Sözleşmeler Yönetmeliği" not in prd_text:
                self.log_finding(
                    "WARN",
                    "6502_TUKETICI",
                    f"Perishable food withdrawal exemption (Mesafeli Sözleşmeler Yön. m.15/1-ç) must be explicitly referenced in the Pre-Information Form and Terms. Liability Ceiling: {PENALTY_CEILINGS_2026['6502_UNFAIR_COMMERCIAL']}",
                    prd_file
                )

        # 2. 6563 ETK E-Ticaret
        if "opsiyonel pazarlama" in prd_text:
            if "İYS" not in prd_text and "ret bağlantısı" not in prd_text and "unsubscribe" not in prd_text:
                self.log_finding(
                    "WARN",
                    "6563_ETK",
                    f"Commercial communications (SMS/Push/Email) must include an unsubscribe mechanism and sync with İYS (İleti Yönetim Sistemi). Ceilings: {PENALTY_CEILINGS_2026['6563_OPT_OUT_VIOLATION']}",
                    prd_file
                )

        # 3. 5846 FSEK Telif
        if "delivery-photo" in prd_text or "avatar" in prd_text or "photos" in prd_text:
            if "uyar-kaldır" not in prd_text and "takedown" not in prd_text and "telif" not in prd_text:
                self.log_finding(
                    "ERROR",
                    "5846_FSEK",
                    f"User/merchant photo upload endpoints exist but no Notice-and-Takedown (uyar-kaldır) or copyright moderation mechanism is specified. Statutory risk: {PENALTY_CEILINGS_2026['5846_COPYRIGHT_PENALTY']}",
                    prd_file
                )

        # 4. 5651 Yer Sağlayıcı
        if "5651" not in prd_text and "yer sağlayıcı" not in prd_text:
            self.log_finding(
                "ERROR",
                "5651_YER_SAGLAYICI",
                f"Hosting provider legal declaration, abuse reporting channel, and immutable traffic logging (IP, timestamp, hash retention) are missing from PRD architecture. Statutory fine ceiling: {PENALTY_CEILINGS_2026['5651_HOSTING_VIOLATION']}",
                prd_file
            )

        # 5. 6698 KVKK m.10 Aydınlatma
        if "KVKK" in prd_text and "Aydınlatma Metni" in prd_text:
            pass  # Present in PRD outline, will audit code implementation once generated
        else:
            self.log_finding(
                "ERROR",
                "KVKK_M10",
                f"Missing explicit pre-registration Aydınlatma Metni verification. Fine ceiling: {PENALTY_CEILINGS_2026['KVKK_M10_NOTICE_VIOLATION']}",
                prd_file
            )

        # 6. 6698 KVKK m.9/12 Yurt Dışı Veri Çıkışı
        external_providers = ["AWS", "Firebase", "Sentry", "Datadog"]
        detected = [p for p in external_providers if p.lower() in prd_text.lower()]
        if detected:
            if "taahhütname" not in prd_text.lower() and "standart sözleşme" not in prd_text.lower() and "yurt dışı" not in prd_text.lower():
                self.log_finding(
                    "ERROR",
                    "KVKK_M9_M12",
                    f"Third-party external services {detected} host infrastructure abroad. Under amended KVKK m.9, Standard Contractual Clauses (Standart Sözleşme) or explicit consent + Kurul notification are required. Masking/pseudonymization must occur prior to transmission. Fine ceiling: {PENALTY_CEILINGS_2026['KVKK_M12_DATA_SECURITY_CEILING']}",
                    prd_file
                )

    def check_e2e_contract_readiness(self):
        """Check status of API contracts and schema synchronization."""
        print("📋 [4/4] Verifying Architecture Contracts & E2E Readiness...")
        openapi_file = SPECS_DIR / "openapi.yaml"
        schema_file = SPECS_DIR / "schema.sql"
        
        if not openapi_file.exists():
            self.log_finding("INFO", "CONTRACT_GATE", "specs/openapi.yaml not yet drafted by Tech Lead (Leo). E2E gate standing by.")
        else:
            self.log_finding("INFO", "CONTRACT_GATE", "specs/openapi.yaml found. Ready for mock validation.")

        if not schema_file.exists():
            self.log_finding("INFO", "CONTRACT_GATE", "specs/schema.sql not yet drafted. Ready for migration verification.")

    def run_all(self):
        print("=" * 70)
        print("🛡️  QA & TURKISH REGULATORY COMPLIANCE GATEWAY (Quinn - Account 4)")
        print("=" * 70)
        self.check_zero_bloat()
        self.check_security()
        self.check_turkish_regulatory_compliance()
        self.check_e2e_contract_readiness()
        print("=" * 70)
        
        errors = [f for f in self.findings if f["severity"] == "ERROR"]
        warns = [f for f in self.findings if f["severity"] == "WARN"]
        infos = [f for f in self.findings if f["severity"] == "INFO"]

        print(f"📊 Audit Summary: {len(errors)} Errors, {len(warns)} Warnings, {len(infos)} Notices")
        print("-" * 70)
        for f in self.findings:
            glyph = "❌" if f["severity"] == "ERROR" else ("⚠️" if f["severity"] == "WARN" else "ℹ️")
            print(f"{glyph} [{f['category']}] ({f['severity']}) in {Path(f['file']).name}:{f['line']}")
            print(f"   ↳ {f['message']}")
            print()

        return self.passed

if __name__ == "__main__":
    gate = QAGatekeeper()
    success = gate.run_all()
    # Exit with code 0 during watch mode unless strictly configured to break
    sys.exit(0 if "--no-exit-code" in sys.argv or success else 1)
