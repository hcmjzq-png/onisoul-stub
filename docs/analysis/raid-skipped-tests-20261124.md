# 上次完整回归中59项跳过清单

2026-11-24最新追加回归共1068项，合计1009通过、59跳过；跳过项目与此前1056项回归时相同。此表只枚举未执行项及条件，不把跳过记为通过。最新完整结果与受限环境重跑说明见[玩法验收](raid-gameplay.md)。

| 测试文件 | 数量 | 跳过条件 |
| --- | ---: | --- |
| `test_cog_client_binary.py` | 1 | requires Cog compatibility client |
| `test_collection_client_binary.py` | 1 | requires the built local PC bundle |
| `test_debug_surface_binary.py` | 1 | requires the locally built F8 bundle |
| `test_gigantic_client_binary.py` | 1 | requires built compatibility client |
| `test_local_native_debug.py` | 1 | requires the local input bundle |
| `test_migration_buttons.py` | 1 | requires original local prefab |
| `test_national_client_binary.py` | 1 | requires built national compatibility client |
| `test_navigator_expiry_compat.py` | 1 | requires installed PC startup script |
| `test_new_player_tutorial_mysql.py` | 13 | isolated MySQL opt-in required |
| `test_paid_pack_client_binary.py` | 1 | requires built local paid-pack client |
| `test_portal.py` | 11 | Install requirements-portal-test.txt to test the optional portal |
| `test_quest_hud_metadata.py` | 4 | requires optional media dependencies |
| `test_research331_e_i_adapter.py` | 7 | explicit disposable loopback MySQL opt-in required |
| `test_research331_i_mysql.py` | 15 | isolated MySQL opt-in required; not an in-memory acceptance |

MySQL三组共35项要求临时数据库并执行建库、删库或清表，未在现有角色库上启用。真实本地实例做过本批扣点、发奖、并发重试与回退验证，但这不等于上述35项全部执行。

资源路径相关9项是环境变量未指定输入，不等于确认资源不存在。HUD的4项因测试解释器缺UnityPy跳过，其中实包检查还需要输入路径。Portal的11项因可选门户测试依赖未安装而跳过。

## 逐项名称

### test_cog_client_binary.py

- `CogClientBinaryTest.test_calls_original_session_keeper_wrapper_and_preserves_cookie_restore`

### test_collection_client_binary.py

- `CollectionClientBinaryTest.test_nonce_uses_initialized_request_and_survives_rpc_retries`

### test_debug_surface_binary.py

- `DebugSurfaceBinaryTest.test_primitive_field_signatures_and_hooks`

### test_gigantic_client_binary.py

- `GiganticClientBinaryTest.test_client_only_uses_normal_entry_and_info_http_not_local_phase_values`

### test_local_native_debug.py

- `LocalNativeDebugTest.test_patch_is_limited_to_original_observation_controls`

### test_migration_buttons.py

- `MigrationButtonsTest.test_real_prefab_keeps_every_unrelated_payload_and_refuses_repatch`

### test_national_client_binary.py

- `NationalClientBinaryTest.test_normal_donation_retains_intent_and_reads_real_shared_rank`

### test_navigator_expiry_compat.py

- `NavigatorExpiryCompatibilityTest.test_real_bundle_roundtrips_two_named_text_assets_and_pc_platform`

### test_new_player_tutorial_mysql.py

- `TutorialMySQLTest.test_atomic_repair_backup_and_persistent_reload`
- `TutorialMySQLTest.test_automatic_finite_cancel_and_accelerate_over_http_sql`
- `TutorialMySQLTest.test_commit_failure_preserves_old_state_and_backup`
- `TutorialMySQLTest.test_field_production_http_restart_and_sql_reward_once`
- `TutorialMySQLTest.test_http_fresh_resume_and_reward_only_once`
- `TutorialMySQLTest.test_http_taken_name_remains_retryable_without_transport_error`
- `TutorialMySQLTest.test_name_migration_refuses_legacy_duplicates_without_changing_saves`
- `TutorialMySQLTest.test_resource_buildings_multiple_recipes_restart_and_upgrade_over_http_sql`
- `TutorialMySQLTest.test_restaurant_build_seven_cycles_upgrade_and_restart_over_http_sql`
- `TutorialMySQLTest.test_second_update_failure_rolls_back_both_players`
- `TutorialMySQLTest.test_shop_whole_set_purchase_and_construction_over_http`
- `TutorialMySQLTest.test_special_inventory_friend_atomic_help_and_evolution_survive_http_sql_restart`
- `TutorialMySQLTest.test_unique_name_index_blocks_races_and_direct_create_bypass`

### test_paid_pack_client_binary.py

- `PaidPackClientBinaryTest.test_lifecycle_uses_existing_local_gate_and_real_token_http_transport`

### test_portal.py

- `PortalTests.test_admin_requires_session_and_mutations_require_csrf`
- `PortalTests.test_chunked_request_body_is_bounded`
- `PortalTests.test_cross_origin_and_nonlocal_preview_are_rejected`
- `PortalTests.test_draft_publish_archive_and_persistence`
- `PortalTests.test_game_queries_are_readonly_and_player_search_is_parameterized`
- `PortalTests.test_local_parcel_confirmation_uses_its_session_preview`
- `PortalTests.test_parcel_catalog_tracks_web_icon_file_availability`
- `PortalTests.test_production_auth_has_no_preview_or_default_password`
- `PortalTests.test_production_parcel_uses_cloud_adapter_and_admin_session`
- `PortalTests.test_unavailable_database_is_unknown_not_zero`
- `PortalTests.test_unknown_api_and_invalid_content_are_rejected`

### test_quest_hud_metadata.py

- `QuestHudMetadataTest.test_actual_hud_keeps_every_object_payload_and_repairs_both_toggles`
- `QuestHudMetadataTest.test_rejects_struct_array_and_incompatible_pointer_layout`
- `QuestHudMetadataTest.test_repair_rejects_unrecognized_bundle`
- `QuestHudMetadataTest.test_toggle_uses_pc_pointer_vector_without_mutating_template`

### test_research331_e_i_adapter.py

- `Research331EMySQLTest.test_durable_lifecycle_retry_revision_and_service_restart`
- `Research331EMySQLTest.test_expiry_transaction_conflicts_with_stale_single_player_save`
- `Research331EMySQLTest.test_issuance_and_claim_rollback_and_persistent_retry`
- `Research331EMySQLTest.test_normal_registry_http_lifecycle_and_precreation_poll`
- `Research331EMySQLTest.test_registered_inbox_concurrent_claim_single_delta_and_relogin_badge`
- `Research331EMySQLTest.test_second_update_and_commit_failure_roll_back_real_sql`
- `Research331EMySQLTest.test_two_service_instances_competing_accept_cannot_exceed_capacity`

### test_research331_i_mysql.py

- `MySQLTransactionsTest.test_01_reverse_order_multiprocess_transfer_shared_counter_and_reload`
- `MySQLTransactionsTest.test_02_unique_receipt_race_applies_once`
- `MySQLTransactionsTest.test_03_body_exception_rolls_back_players_and_new_record`
- `MySQLTransactionsTest.test_04_sql_failure_after_player_update_rolls_back_all`
- `MySQLTransactionsTest.test_05_commit_failure_before_commit_and_retry`
- `MySQLTransactionsTest.test_06_existing_single_writer_cas_and_expected_revisions`
- `MySQLTransactionsTest.test_07_nested_standalone_save_and_bad_payload_cannot_half_commit`
- `MySQLTransactionsTest.test_08_missing_player_and_key_set_changes_fail`
- `MySQLTransactionsTest.test_09_lock_timeout_is_full_rollback_then_explicit_retry`
- `MySQLTransactionsTest.test_10_social_offer_accept_reload_dissolve_uses_real_adapter`
- `MySQLTransactionsTest.test_11_shared_binary_identity_revision_and_tombstone`
- `MySQLTransactionsTest.test_12_read_only_and_bad_revision_preserve_all_bytes`
- `MySQLTransactionsTest.test_13_legacy_save_competes_with_locked_multiwriter`
- `MySQLTransactionsTest.test_14_lost_commit_ack_is_not_replayed_and_receipt_recovers_result`
- `MySQLTransactionsTest.test_15_json_scalar_type_changes_are_not_suppressed_by_python_equality`
