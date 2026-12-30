# Documentation sitemap

Flat crawl map for Skillware documentation. Category hubs and skill catalog pages
are one hop from this file; runtime bundles stay under `skills/<category>/<skill_name>/`
with unchanged `SkillLoader.load_skill("<category>/<skill_name>")` IDs.

[Project README](../README.md) · [Comparison](../COMPARISON.md) · [Skill library](skills/README.md) · [Glossary](glossary.md)

## Guides

### Framework and Governance

- [Introduction](introduction.md)
- [Vision](vision.md)
- [Comparison](../COMPARISON.md)
- [Glossary](glossary.md)
- [Testing](TESTING.md)
- [Contributing](../CONTRIBUTING.md)
- [Agent-native workflow](contributing/ai_native_workflow.md)
- [Inclusive language](contributing/inclusive-language.md)
- [Issue resolver profile](contributing/issue_resolver_profile.md)
- [Examples index](../examples/README.md)

### Security and Trust

- [Security overview](security/README.md)
- [Skill trust model](security/skill-trust-model.md)

### Usage and Configuration

- [Usage guides](usage/README.md)
- [SkillContext reference](usage/skill_context.md)
- [Agent loops](usage/agent_loops.md)
- [Skill chaining](usage/skill_chaining.md)
- [CLI reference](usage/cli.md)
- [Dispatch audit trail & telemetry](usage/audit_trail.md)
- [Install extras](usage/install_extras.md)
- [API keys](usage/api_keys.md)
- [EVM operator config](usage/evm_operator_config.md)
- [Address book operator config](usage/addressbook_operator_config.md)
- [Skill usage template](usage/skill_usage_template.md)

### Host LLM and Cloud Integrations

- [Enterprise cloud](usage/enterprise_cloud.md)
- [OpenAI](usage/openai.md)
- [OpenAI-compatible hosts](usage/openai_compatible.md)
- [Anthropic Claude](usage/claude.md)
- [Google Gemini](usage/gemini.md)
- [Google Cloud Vertex AI](usage/vertex.md)
- [Amazon Bedrock](usage/bedrock.md)
- [Microsoft Azure OpenAI](usage/azure_openai.md)
- [DeepSeek](usage/deepseek.md)
- [Ollama](usage/ollama.md)

## Skill category hubs

### Bio

- [Bio hub](skills/bio/README.md)
- [`bio/sequence_ops`](skills/bio/sequence_ops.md)

### Compliance

- [Compliance hub](skills/compliance/README.md)
- [`compliance/mica_module`](skills/compliance/mica_module.md)
- [`compliance/pii_masker`](skills/compliance/pii_masker.md)
- [`compliance/tos_evaluator`](skills/compliance/tos_evaluator.md)

### Creative

- [Creative hub](skills/creative/README.md)
- [`creative/bg_remover`](skills/creative/bg_remover.md)
- [`creative/deck_builder`](skills/creative/deck_builder.md)

### Data Engineering

- [Data Engineering hub](skills/data_engineering/README.md)
- [`data_engineering/evm_explorer_exporter`](skills/data_engineering/evm_explorer_exporter.md)
- [`data_engineering/novelty_extractor`](skills/data_engineering/novelty_extractor.md)
- [`data_engineering/semantic_web_proxy`](skills/data_engineering/semantic_web_proxy.md)
- [`data_engineering/synthetic_generator`](skills/data_engineering/synthetic_generator.md)
- [`data_engineering/telemetry_normalizer`](skills/data_engineering/telemetry_normalizer.md)
- [`data_engineering/unit_normalizer`](skills/data_engineering/unit_normalizer.md)

### DeFi

- [DeFi hub](skills/defi/README.md)
- [`defi/evm_reader`](skills/defi/evm_reader.md)
- [`defi/evm_tx_handler`](skills/defi/evm_tx_handler.md)
- [`defi/gas_estimator`](skills/defi/gas_estimator.md)
- [`defi/token_security_scanner`](skills/defi/token_security_scanner.md)

### Dev Tools

- [Dev Tools hub](skills/dev_tools/README.md)
- [`dev_tools/issue_resolver`](skills/dev_tools/issue_resolver.md)
- [`dev_tools/skill_advisor`](skills/dev_tools/skill_advisor.md)

### Finance

- [Finance hub](skills/finance/README.md)
- [`finance/ephemeral_wallet`](skills/finance/ephemeral_wallet.md)
- [`finance/technical_indicators`](skills/finance/technical_indicators.md)
- [`finance/uk_companies_house_handler`](skills/finance/uk_companies_house_handler.md)
- [`finance/wallet_screening`](skills/finance/wallet_screening.md)

### Linguistics

- [Linguistics hub](skills/linguistics/README.md)
- [`linguistics/korean_slang`](skills/linguistics/korean_slang.md)

### Monitoring

- [Monitoring hub](skills/monitoring/README.md)
- [`monitoring/kpi_gate`](skills/monitoring/kpi_gate.md)
- [`monitoring/rpc_health_probe`](skills/monitoring/rpc_health_probe.md)
- [`monitoring/token_limiter`](skills/monitoring/token_limiter.md)

### Networking

- [Networking hub](skills/networking/README.md)
- [`networking/geo_ip_rotator`](skills/networking/geo_ip_rotator.md)

### Office

- [Office hub](skills/office/README.md)
- [`office/gmail_handler`](skills/office/gmail_handler.md)
- [`office/pdf_form_filler`](skills/office/pdf_form_filler.md)
- [`office/web_form_mapper`](skills/office/web_form_mapper.md)

### Optimization

- [Optimization hub](skills/optimization/README.md)
- [`optimization/context_optimizer`](skills/optimization/context_optimizer.md)
- [`optimization/prompt_rewriter`](skills/optimization/prompt_rewriter.md)

### Security

- [Security hub](skills/security/README.md)
- [`security/deceptive_ui_guard`](skills/security/deceptive_ui_guard.md)
- [`security/deepfake_guard`](skills/security/deepfake_guard.md)
- [`security/prompt_injection_firewall`](skills/security/prompt_injection_firewall.md)

### Wellness

- [Wellness hub](skills/wellness/README.md)
- [`wellness/mental_coach`](skills/wellness/mental_coach.md)
