# Отчёт: этап 2, исправления

Снятие задач из unplaced выполняется в общей операции песочницы и подтверждения; журнал сохраняет прежнее время и NULL для нового. Проверка после записи учитывает отсутствие таких задач, итог включает снятия. Добавлены русские описания шести инструментов и тесты подтверждения, песочницы, отсутствующей записи и отката.

Файлы: app/db.py, app/apply.py, app/tools.py, tests/test_apply.py, app/llm.py, app/scheduler.py, tests/fake_llm.py, tests/test_llm.py (только удаление BOM), docs/отчёт-этап-2-fix.md.

Проверка UTF-8 без BOM в исходных файлах app/ и tests/: ошибок нет. Число вхождений трёх подряд идущих вопросительных знаков: 0.

Неясные вопросы: нет. Миграция существующих баз в задании не предусмотрена: обновлённая схема применяется к новым базам.

Полный вывод тестов:

```
test_active (test_agent.AgentTests.test_active) ... ok
test_ask_answer (test_agent.AgentTests.test_ask_answer) ... ok
test_bad_json (test_agent.AgentTests.test_bad_json) ... ok
test_guard_repair (test_agent.AgentTests.test_guard_repair) ... ok
test_limit_continue (test_agent.AgentTests.test_limit_continue) ... ok
test_model_error (test_agent.AgentTests.test_model_error) ... ok
test_multiple_tool_calls (test_agent.AgentTests.test_multiple_tool_calls) ... ok
test_no_changes_accepted (test_agent.AgentTests.test_no_changes_accepted) ... ok
test_no_changes_rejected (test_agent.AgentTests.test_no_changes_rejected) ... ok
test_resume_stale (test_agent.AgentTests.test_resume_stale) ... ok
test_submit (test_agent.AgentTests.test_submit) ... ok
test_tool_error (test_agent.AgentTests.test_tool_error) ... ok
test_check_intervals (test_agent.ToolsTests.test_check_intervals) ... ok
test_prompts (test_agent.ToolsTests.test_prompts) ... ok
test_read_calendar (test_agent.ToolsTests.test_read_calendar) ... ok
test_read_tasks (test_agent.ToolsTests.test_read_tasks) ... ok
test_confirm (test_apply.ApplyTests.test_confirm) ... ok
test_reject (test_apply.ApplyTests.test_reject) ... ok
test_repeat (test_apply.ApplyTests.test_repeat) ... ok
test_rollback (test_apply.ApplyTests.test_rollback) ... ok
test_sandbox (test_apply.ApplyTests.test_sandbox) ... ok
test_stale (test_apply.ApplyTests.test_stale) ... ok
test_tool_descriptions_are_russian (test_apply.ApplyTests.test_tool_descriptions_are_russian) ... ok
test_unplaced_removal_rolls_back_on_failure (test_apply.ApplyTests.test_unplaced_removal_rolls_back_on_failure) ... ok
test_unplaced_removes_existing_placement (test_apply.ApplyTests.test_unplaced_removes_existing_placement) ... ok
test_unplaced_without_existing_placement_has_no_operation (test_apply.ApplyTests.test_unplaced_without_existing_placement_has_no_operation) ... ok
test_verify_tamper (test_apply.ApplyTests.test_verify_tamper) ... ok
test_add_invalid (test_db.DatabaseTests.test_add_invalid) ... ok
test_add_valid (test_db.DatabaseTests.test_add_valid) ... ok
test_invalid_date (test_db.DatabaseTests.test_invalid_date) ... ok
test_reset_clears_harness (test_db.DatabaseTests.test_reset_clears_harness) ... ok
test_seed (test_db.DatabaseTests.test_seed) ... ok
test_snapshot_deterministic (test_db.DatabaseTests.test_snapshot_deterministic) ... ok
test_apply_checks (test_guard.GuardTests.test_apply_checks) ... ok
test_bad_structure (test_guard.GuardTests.test_bad_structure) ... ok
test_due (test_guard.GuardTests.test_due) ... ok
test_duplicate (test_guard.GuardTests.test_duplicate) ... ok
test_duration (test_guard.GuardTests.test_duration) ... ok
test_empty_reason (test_guard.GuardTests.test_empty_reason) ... ok
test_empty_summary (test_guard.GuardTests.test_empty_summary) ... ok
test_event_overlap (test_guard.GuardTests.test_event_overlap) ... ok
test_extra_key (test_guard.GuardTests.test_extra_key) ... ok
test_missing (test_guard.GuardTests.test_missing) ... ok
test_task_overlap (test_guard.GuardTests.test_task_overlap) ... ok
test_unknown (test_guard.GuardTests.test_unknown) ... ok
test_unplaced_allowed_if_impossible (test_guard.GuardTests.test_unplaced_allowed_if_impossible) ... ok
test_unplaced_when_feasible (test_guard.GuardTests.test_unplaced_when_feasible) ... ok
test_valid (test_guard.GuardTests.test_valid) ... ok
test_workday (test_guard.GuardTests.test_workday) ... ok
test_5xx_retry (test_llm.LLMTests.test_5xx_retry) ... ok
test_check_model (test_llm.LLMTests.test_check_model) ... ok
test_http_4xx_no_retry (test_llm.LLMTests.test_http_4xx_no_retry) ... ok
test_network_retry (test_llm.LLMTests.test_network_retry) ... ok
test_parse_error (test_llm.LLMTests.test_parse_error) ... ok
test_parse_response (test_llm.LLMTests.test_parse_response) ... ok
test_timeout_retry (test_llm.LLMTests.test_timeout_retry) ... ok
test_diff (test_rules.RulesTests.test_diff) ... ok
test_feasible_seed (test_rules.RulesTests.test_feasible_seed) ... ok
test_free_windows (test_rules.RulesTests.test_free_windows) ... ok
test_overfull (test_rules.RulesTests.test_overfull) ... ok
test_overlapping_events (test_rules.RulesTests.test_overlapping_events) ... ok
test_parse_format (test_rules.RulesTests.test_parse_format) ... ok
test_urgent_feasible (test_rules.RulesTests.test_urgent_feasible) ... ok
test_active_run (test_scheduler.SchedulerTests.test_active_run) ... ok
test_due_once_and_persistent (test_scheduler.SchedulerTests.test_due_once_and_persistent) ... ok
test_duplicate (test_scheduler.SchedulerTests.test_duplicate) ... ok
test_invalid_date (test_scheduler.SchedulerTests.test_invalid_date) ... ok
test_not_early (test_scheduler.SchedulerTests.test_not_early) ... ok

----------------------------------------------------------------------
Ran 68 tests in 54.451s

OK
```
