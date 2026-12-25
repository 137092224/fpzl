// 由 scripts/gen-api.mjs 从后端的接口定义生成，不要手改。后端改了接口就重新跑 pnpm gen:api
export interface paths {
    "/api/v1/health": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Health
         * @description 存活检查：能连上数据库才算正常。
         */
        get: operations["health_api_v1_health_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/rules/defaults": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Rule Defaults
         * @description 全员只读：餐补日标准、餐补策略、差旅补贴日标准。实时读自 settings_rules，
         *     财务在后台改完立即生效。
         */
        get: operations["rule_defaults_api_v1_rules_defaults_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/login": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Login */
        post: operations["login_api_v1_auth_login_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/refresh": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Refresh */
        post: operations["refresh_api_v1_auth_refresh_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/logout": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Logout */
        post: operations["logout_api_v1_auth_logout_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/me": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Me */
        get: operations["me_api_v1_auth_me_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/auth/change-password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Change Password */
        post: operations["change_password_api_v1_auth_change_password_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/users": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Users */
        get: operations["list_users_api_v1_admin_users_get"];
        put?: never;
        /** Create User */
        post: operations["create_user_api_v1_admin_users_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/users/{user_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        /** Update User */
        patch: operations["update_user_api_v1_admin_users__user_id__patch"];
        trace?: never;
    };
    "/api/v1/admin/users/{user_id}/reset-password": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Reset Password */
        post: operations["reset_password_api_v1_admin_users__user_id__reset_password_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/rules": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List Rules
         * @description 全部规则。还没改过的键也给出来（默认值），页面上不用再写一份默认值。
         */
        get: operations["list_rules_api_v1_admin_rules_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/rules/{key}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /**
         * Set Rule
         * @description 整个替换一条规则的值。请求体就是这条规则的值，结构和取值范围见 docs/03-数据模型.md 第 6 节。
         */
        put: operations["set_rule_api_v1_admin_rules__key__put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Create Import */
        post: operations["create_import_api_v1_imports_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/{task_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Import */
        get: operations["get_import_api_v1_imports__task_id__get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/{task_id}/items": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Import Items */
        get: operations["list_import_items_api_v1_imports__task_id__items_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/imports/{task_id}/events": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Import Events
         * @description 进度推送。这里不能用跟着请求走的数据库会话：响应要发很久，会话开着就等于一直占着连接池。
         */
        get: operations["import_events_api_v1_imports__task_id__events_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invoices": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Invoices */
        get: operations["list_invoices_api_v1_invoices_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invoices/summary": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Invoice Summary
         * @description 各种状态各有多少张，页面顶部的数字用。
         */
        get: operations["invoice_summary_api_v1_invoices_summary_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invoices/{invoice_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Invoice */
        get: operations["get_invoice_api_v1_invoices__invoice_id__get"];
        put?: never;
        post?: never;
        /** Delete Invoice */
        delete: operations["delete_invoice_api_v1_invoices__invoice_id__delete"];
        options?: never;
        head?: never;
        /** Update Invoice */
        patch: operations["update_invoice_api_v1_invoices__invoice_id__patch"];
        trace?: never;
    };
    "/api/v1/invoices/{invoice_id}/file": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Get Invoice File
         * @description 取原件。存储目录不对外暴露，只能经过这里、过了权限检查才能读。
         */
        get: operations["get_invoice_file_api_v1_invoices__invoice_id__file_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invoices/{invoice_id}/similar": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * Similar Invoices
         * @description 第三层软预警用来看：销方、金额、日期相近的已报销发票。
         *
         *     QA-D2：普通员工只看得到自己名下的相似票，不暴露其他员工的姓名/票号/备注；
         *     财务和管理员保留全公司结果，便于核对跨人重复报销。
         */
        get: operations["similar_invoices_api_v1_invoices__invoice_id__similar_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/invoices/{invoice_id}/review": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Review Invoice */
        post: operations["review_invoice_api_v1_invoices__invoice_id__review_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Batches */
        get: operations["list_batches_api_v1_batches_get"];
        put?: never;
        /**
         * Create Batch
         * @description A 模式勾选发票加补贴；B2 模式交明细行，服务端自动配票。锁不上的票在 failed_invoice_ids 里。
         */
        post: operations["create_batch_api_v1_batches_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Get Batch */
        get: operations["get_batch_api_v1_batches__batch_id__get"];
        put?: never;
        post?: never;
        /** Delete Batch */
        delete: operations["delete_batch_api_v1_batches__batch_id__delete"];
        options?: never;
        head?: never;
        /** Update Batch */
        patch: operations["update_batch_api_v1_batches__batch_id__patch"];
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/invoices": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Add Invoices */
        post: operations["add_invoices_api_v1_batches__batch_id__invoices_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/invoices/{invoice_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Remove Invoice */
        delete: operations["remove_invoice_api_v1_batches__batch_id__invoices__invoice_id__delete"];
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/allowances": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Replace Allowances */
        put: operations["replace_allowances_api_v1_batches__batch_id__allowances_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/rows": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        /** Replace Rows */
        put: operations["replace_rows_api_v1_batches__batch_id__rows_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/match": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Rematch */
        post: operations["rematch_api_v1_batches__batch_id__match_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/cells/{cell_id}/candidates": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Candidates */
        get: operations["candidates_api_v1_batches__batch_id__cells__cell_id__candidates_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/cells/{cell_id}/swap": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Swap */
        post: operations["swap_api_v1_batches__batch_id__cells__cell_id__swap_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/cells/{cell_id}/unvouchered": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Unvouchered */
        post: operations["unvouchered_api_v1_batches__batch_id__cells__cell_id__unvouchered_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/submit": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Submit */
        post: operations["submit_api_v1_batches__batch_id__submit_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/withdraw": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Withdraw */
        post: operations["withdraw_api_v1_batches__batch_id__withdraw_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/return": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Return Batch */
        post: operations["return_batch_api_v1_batches__batch_id__return_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/archive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Archive */
        post: operations["archive_api_v1_batches__batch_id__archive_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/unarchive": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Unarchive */
        post: operations["unarchive_api_v1_batches__batch_id__unarchive_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/outputs/merged-pdf": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Merged Pdf */
        post: operations["merged_pdf_api_v1_batches__batch_id__outputs_merged_pdf_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/outputs/detail-xlsx": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Detail Xlsx */
        post: operations["detail_xlsx_api_v1_batches__batch_id__outputs_detail_xlsx_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/outputs/voucher": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /** Voucher */
        post: operations["voucher_api_v1_batches__batch_id__outputs_voucher_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/batches/{batch_id}/outputs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Outputs */
        get: operations["list_outputs_api_v1_batches__batch_id__outputs_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/print-offsets": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Print Offsets */
        get: operations["list_print_offsets_api_v1_print_offsets_get"];
        /** Save Print Offset */
        put: operations["save_print_offset_api_v1_print_offsets_put"];
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/ai-models": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Ai Models */
        get: operations["list_ai_models_api_v1_admin_ai_models_get"];
        put?: never;
        /** Create Ai Model */
        post: operations["create_ai_model_api_v1_admin_ai_models_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/ai-models/{model_id}": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        post?: never;
        /** Delete Ai Model */
        delete: operations["delete_ai_model_api_v1_admin_ai_models__model_id__delete"];
        options?: never;
        head?: never;
        /** Update Ai Model */
        patch: operations["update_ai_model_api_v1_admin_ai_models__model_id__patch"];
        trace?: never;
    };
    "/api/v1/admin/ai-models/{model_id}/test": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * Test Ai Model
         * @description 连通性测试。不记用量、不记审计；密钥解不开时 ok=false 并说明原因。
         */
        post: operations["test_ai_model_api_v1_admin_ai_models__model_id__test_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/ai-usage": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Ai Usage */
        get: operations["list_ai_usage_api_v1_admin_ai_usage_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/audit-logs": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** List Audit Logs */
        get: operations["list_audit_logs_api_v1_admin_audit_logs_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/stats": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /** Admin Stats */
        get: operations["admin_stats_api_v1_admin_stats_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/user-options": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        /**
         * List User Options
         * @description 供财务和管理员按姓名筛选批次/审计/AI 用量使用（QA-E3），只返回最小非敏感字段。
         */
        get: operations["list_user_options_api_v1_admin_user_options_get"];
        put?: never;
        post?: never;
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
    "/api/v1/admin/history-import": {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        get?: never;
        put?: never;
        /**
         * History Import
         * @description 上传历史已报销发票清单（xlsx）。preview=true 只解析校验不入库。
         */
        post: operations["history_import_api_v1_admin_history_import_post"];
        delete?: never;
        options?: never;
        head?: never;
        patch?: never;
        trace?: never;
    };
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** AdminStats */
        AdminStats: {
            /** Invoice Status Counts */
            invoice_status_counts: {
                [key: string]: number;
            };
            /** Pending Review */
            pending_review: number;
            /** Held */
            held: number;
            /** Total Users */
            total_users: number;
            /** Storage Used Bytes */
            storage_used_bytes: number;
            /** Storage Quota Bytes */
            storage_quota_bytes: number;
            /** Batch Status Counts */
            batch_status_counts: {
                [key: string]: number;
            };
            /** Monthly Imports */
            monthly_imports: components["schemas"]["MonthlyImport"][];
            /** Ai Calls 30D */
            ai_calls_30d: number;
            /** Ai Failed 30D */
            ai_failed_30d: number;
        };
        /** AiModelCreate */
        AiModelCreate: {
            /** Name */
            name: string;
            /** Provider */
            provider: string;
            /** Model */
            model: string;
            /**
             * Capability
             * @default vision
             */
            capability: string;
            /** Base Url */
            base_url: string;
            /** Api Key */
            api_key: string;
            /**
             * Is Primary
             * @default false
             */
            is_primary: boolean;
            /**
             * Priority
             * @default 0
             */
            priority: number;
            /**
             * Enabled
             * @default true
             */
            enabled: boolean;
        };
        /** AiModelPublic */
        AiModelPublic: {
            /** Id */
            id: number;
            /** Name */
            name: string;
            /** Provider */
            provider: string;
            /** Model */
            model: string;
            /** Capability */
            capability: string;
            /** Base Url */
            base_url: string;
            /** Api Key Last4 */
            api_key_last4?: string | null;
            /** Is Primary */
            is_primary: boolean;
            /** Priority */
            priority: number;
            /** Enabled */
            enabled: boolean;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** AiModelTestResult */
        AiModelTestResult: {
            /** Ok */
            ok: boolean;
            /** Latency Ms */
            latency_ms: number;
            /** Error */
            error?: string | null;
            /** Model */
            model: string;
        };
        /**
         * AiModelUpdate
         * @description PATCH：只改传了的字段。api_key 不传（或传空）表示密钥不变。
         */
        AiModelUpdate: {
            /** Name */
            name?: string | null;
            /** Provider */
            provider?: string | null;
            /** Model */
            model?: string | null;
            /** Capability */
            capability?: string | null;
            /** Base Url */
            base_url?: string | null;
            /** Api Key */
            api_key?: string | null;
            /** Is Primary */
            is_primary?: boolean | null;
            /** Priority */
            priority?: number | null;
            /** Enabled */
            enabled?: boolean | null;
        };
        /** AiUsageItem */
        AiUsageItem: {
            /** Id */
            id: number;
            /** User Id */
            user_id: number;
            /** User Name */
            user_name?: string | null;
            /** Model Config Id */
            model_config_id: number;
            /** Model Name */
            model_name?: string | null;
            /** Invoice Id */
            invoice_id?: number | null;
            /** Purpose */
            purpose: string;
            /** Input Tokens */
            input_tokens: number;
            /** Output Tokens */
            output_tokens: number;
            /** Latency Ms */
            latency_ms: number;
            /** Ok */
            ok: boolean;
            /** Error */
            error?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
        };
        /** AiUsagePage */
        AiUsagePage: {
            /** Items */
            items: components["schemas"]["AiUsageItem"][];
            /** Total */
            total: number;
            summary: components["schemas"]["AiUsageSummary"];
        };
        /**
         * AiUsageSummary
         * @description 按筛选条件算的汇总，不分页。没有调用时各项为 0。
         */
        AiUsageSummary: {
            /** Total Calls */
            total_calls: number;
            /** Total Input Tokens */
            total_input_tokens: number;
            /** Total Output Tokens */
            total_output_tokens: number;
            /** Avg Latency Ms */
            avg_latency_ms: number;
            /** Failed Calls */
            failed_calls: number;
        };
        /** AllocationOut */
        AllocationOut: {
            /** Invoice Id */
            invoice_id: number;
            /** Allocated Cents */
            allocated_cents: number;
        };
        /**
         * AllowanceIn
         * @description 一条无票补贴。金额不由前端传，服务端按 days * rate_cents 算。
         */
        AllowanceIn: {
            /** Kind */
            kind: string;
            /**
             * Start Date
             * Format: date
             */
            start_date: string;
            /**
             * End Date
             * Format: date
             */
            end_date: string;
            /** Place */
            place?: string | null;
            /** Days */
            days: number;
            /** Rate Cents */
            rate_cents: number;
        };
        /** AllowanceOut */
        AllowanceOut: {
            /** Id */
            id: number;
            /** Kind */
            kind: string;
            /**
             * Start Date
             * Format: date
             */
            start_date: string;
            /**
             * End Date
             * Format: date
             */
            end_date: string;
            /** Place */
            place: string | null;
            /** Days */
            days: number;
            /** Rate Cents */
            rate_cents: number;
            /** Amount Cents */
            amount_cents: number;
        };
        /** AllowancesIn */
        AllowancesIn: {
            /** Allowances */
            allowances?: components["schemas"]["AllowanceIn"][];
        };
        /** AuditLogItem */
        AuditLogItem: {
            /** Id */
            id: number;
            /** Actor Id */
            actor_id: number;
            /** Actor Name */
            actor_name?: string | null;
            /** Action */
            action: string;
            /** Entity Type */
            entity_type: string;
            /** Entity Id */
            entity_id: number;
            /** Detail */
            detail?: {
                [key: string]: unknown;
            };
            /** Ip */
            ip?: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
        };
        /** BatchCreate */
        BatchCreate: {
            /** Source Mode */
            source_mode: string;
            /** Title */
            title: string;
            /**
             * Voucher Type
             * @default simaa
             */
            voucher_type: string;
            /** Invoice Ids */
            invoice_ids?: number[];
            /** Allowances */
            allowances?: components["schemas"]["AllowanceIn"][];
            /** Rows */
            rows?: components["schemas"]["RowIn"][];
            /** Paste Text */
            paste_text?: string | null;
            /** Meal Rate Cents */
            meal_rate_cents?: number | null;
            /** Meal Strategy */
            meal_strategy?: string | null;
            trip?: components["schemas"]["TripIn"] | null;
            /**
             * Loan Cents
             * @default 0
             */
            loan_cents: number;
        };
        /** BatchDetail */
        BatchDetail: {
            /** Id */
            id: number;
            /** Batch No */
            batch_no: string;
            /** User Id */
            user_id: number;
            /** User Name */
            user_name?: string | null;
            /** Title */
            title: string;
            /** Source Mode */
            source_mode: string;
            /** Voucher Type */
            voucher_type: string;
            /** Status */
            status: string;
            /** Invoice Total Cents */
            invoice_total_cents: number;
            /** Allowance Total Cents */
            allowance_total_cents: number;
            /** Unvouchered Total Cents */
            unvouchered_total_cents: number;
            /** Grand Total Cents */
            grand_total_cents: number;
            /** Loan Cents */
            loan_cents: number;
            /** Meal Rate Cents */
            meal_rate_cents: number | null;
            /** Meal Strategy */
            meal_strategy: string | null;
            /** Trip Start Date */
            trip_start_date: string | null;
            /** Trip End Date */
            trip_end_date: string | null;
            /** Trip Days */
            trip_days: number | null;
            /** Trip Route */
            trip_route: string | null;
            /** Trip Purpose */
            trip_purpose: string | null;
            /** Submitted At */
            submitted_at: string | null;
            /** Archived At */
            archived_at: string | null;
            /** Returned At */
            returned_at: string | null;
            /** Return Reason */
            return_reason: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /**
             * Invoice Count
             * @default 0
             */
            invoice_count: number;
            /**
             * Missing Cents
             * @default 0
             */
            missing_cents: number;
            /** Rows */
            rows?: components["schemas"]["BatchRowOut"][];
            /** Cells */
            cells?: components["schemas"]["CellOut"][];
            /** Allowances */
            allowances?: components["schemas"]["AllowanceOut"][];
            /** Invoices */
            invoices?: components["schemas"]["BatchInvoiceOut"][];
            /** Outputs */
            outputs?: components["schemas"]["BatchOutputOut"][];
            /** Category Totals */
            category_totals?: {
                [key: string]: number;
            };
            /** Failed Invoice Ids */
            failed_invoice_ids?: number[];
        };
        /** BatchInvoiceOut */
        BatchInvoiceOut: {
            /** Invoice Id */
            invoice_id: number;
            /** Allocated Cents */
            allocated_cents: number;
            /** Cell Match Id */
            cell_match_id: number | null;
            invoice: components["schemas"]["InvoiceSummary"];
        };
        /** BatchOutputOut */
        BatchOutputOut: {
            /** Id */
            id: number;
            /** Kind */
            kind: string;
            /** File Sha256 */
            file_sha256: string;
            /** Params */
            params: {
                [key: string]: unknown;
            };
            /** Generated By */
            generated_by: number;
            /**
             * Generated At
             * Format: date-time
             */
            generated_at: string;
        };
        /** BatchRowOut */
        BatchRowOut: {
            /** Id */
            id: number;
            /** Row No */
            row_no: number;
            /**
             * Expense Date
             * Format: date
             */
            expense_date: string;
            /** Project */
            project: string;
            /** Meal Cents */
            meal_cents: number;
            /** Lodging Cents */
            lodging_cents: number;
            /** Fuel Cents */
            fuel_cents: number;
            /** Transport Cents */
            transport_cents: number;
            /** Other Cents */
            other_cents: number;
            /** Note */
            note: string | null;
            /** Subtotal Cents */
            subtotal_cents: number;
        };
        /** BatchSummary */
        BatchSummary: {
            /** Id */
            id: number;
            /** Batch No */
            batch_no: string;
            /** User Id */
            user_id: number;
            /** User Name */
            user_name?: string | null;
            /** Title */
            title: string;
            /** Source Mode */
            source_mode: string;
            /** Voucher Type */
            voucher_type: string;
            /** Status */
            status: string;
            /** Invoice Total Cents */
            invoice_total_cents: number;
            /** Allowance Total Cents */
            allowance_total_cents: number;
            /** Unvouchered Total Cents */
            unvouchered_total_cents: number;
            /** Grand Total Cents */
            grand_total_cents: number;
            /** Loan Cents */
            loan_cents: number;
            /** Meal Rate Cents */
            meal_rate_cents: number | null;
            /** Meal Strategy */
            meal_strategy: string | null;
            /** Trip Start Date */
            trip_start_date: string | null;
            /** Trip End Date */
            trip_end_date: string | null;
            /** Trip Days */
            trip_days: number | null;
            /** Trip Route */
            trip_route: string | null;
            /** Trip Purpose */
            trip_purpose: string | null;
            /** Submitted At */
            submitted_at: string | null;
            /** Archived At */
            archived_at: string | null;
            /** Returned At */
            returned_at: string | null;
            /** Return Reason */
            return_reason: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
            /**
             * Invoice Count
             * @default 0
             */
            invoice_count: number;
            /**
             * Missing Cents
             * @default 0
             */
            missing_cents: number;
        };
        /**
         * BatchUpdate
         * @description 改草稿的基本信息。改餐补标准/策略只改快照，不自动重配，前端再调 match。
         */
        BatchUpdate: {
            /** Title */
            title?: string | null;
            /** Voucher Type */
            voucher_type?: string | null;
            /** Loan Cents */
            loan_cents?: number | null;
            /** Meal Rate Cents */
            meal_rate_cents?: number | null;
            /** Meal Strategy */
            meal_strategy?: string | null;
            trip?: components["schemas"]["TripIn"] | null;
        };
        /** Body_create_import_api_v1_imports_post */
        Body_create_import_api_v1_imports_post: {
            /** Files */
            files: string[];
        };
        /** Body_history_import_api_v1_admin_history_import_post */
        Body_history_import_api_v1_admin_history_import_post: {
            /**
             * File
             * Format: binary
             */
            file: string;
            /**
             * Preview
             * @default false
             */
            preview: boolean;
            /** User Id */
            user_id?: number | null;
        };
        /** CandidateInvoice */
        CandidateInvoice: {
            /** Id */
            id: number;
            /** Status */
            status: string;
            /** Layout Type */
            layout_type: string;
            /** Invoice Type */
            invoice_type: string | null;
            /** Invoice Number */
            invoice_number: string | null;
            /** Invoice Code */
            invoice_code: string | null;
            /** Seller Name */
            seller_name: string | null;
            /** Issue Date */
            issue_date: string | null;
            /** Amount Cents */
            amount_cents: number | null;
            /** Tax Cents */
            tax_cents: number | null;
            /** Total Cents */
            total_cents: number | null;
            /** Buyer Name */
            buyer_name: string | null;
            /** Buyer Kind */
            buyer_kind: string;
            /** Category */
            category: string | null;
            /** Category Source */
            category_source: string | null;
            /** Remark */
            remark: string | null;
            /** User Id */
            user_id: number;
            /** User Name */
            user_name?: string | null;
            /**
             * Suspect Duplicate
             * @default false
             */
            suspect_duplicate: boolean;
            /** Locked By Batch Id */
            locked_by_batch_id: number | null;
            /** Locked Batch No */
            locked_batch_no?: string | null;
            /** Red Flushed At */
            red_flushed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** File Kinds */
            file_kinds?: string[];
            /**
             * Bound
             * @default false
             */
            bound: boolean;
            /**
             * Allocated Cents
             * @default 0
             */
            allocated_cents: number;
        };
        /** CandidatesResult */
        CandidatesResult: {
            /** Items */
            items: components["schemas"]["CandidateInvoice"][];
            /** Total */
            total: number;
        };
        /** CellOut */
        CellOut: {
            /** Id */
            id: number;
            /** Row Id */
            row_id: number;
            /** Row No */
            row_no: number;
            /** Category */
            category: string;
            /** Amount Cents */
            amount_cents: number;
            /** Allowance Cents */
            allowance_cents: number;
            /** Invoice Cents */
            invoice_cents: number;
            /** Missing Cents */
            missing_cents: number;
            /** Unvouchered Cents */
            unvouchered_cents: number;
            /** Match Method */
            match_method: string;
            /** Invoice Ids */
            invoice_ids: number[];
            /** Allocations */
            allocations: components["schemas"]["AllocationOut"][];
            /**
             * Date Off
             * @default false
             */
            date_off: boolean;
        };
        /** ChangePasswordRequest */
        ChangePasswordRequest: {
            /** Old Password */
            old_password: string;
            /** New Password */
            new_password: string;
        };
        /** DetailXlsxIn */
        DetailXlsxIn: Record<string, never>;
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
        };
        /**
         * HistoryImportResult
         * @description preview=true 时填 total/valid/invalid/rows/duplicates；
         *     preview=false 时填 total/imported/duplicates/invalid/errors。
         *     duplicates 两种情况都是重复的票号列表，duplicates_count 是它的长度。
         */
        HistoryImportResult: {
            /** Preview */
            preview: boolean;
            /** Total */
            total: number;
            /** Valid */
            valid?: number | null;
            /** Invalid */
            invalid: number;
            /** Imported */
            imported?: number | null;
            /** Duplicates */
            duplicates: string[];
            /**
             * Duplicates Count
             * @default 0
             */
            duplicates_count: number;
            /** Rows */
            rows?: {
                [key: string]: unknown;
            }[];
            /** Errors */
            errors?: {
                [key: string]: unknown;
            }[];
        };
        /** ImportItemPublic */
        ImportItemPublic: {
            /** Id */
            id: number;
            /** File Name */
            file_name: string;
            /** Result */
            result: string;
            /** Invoice Id */
            invoice_id: number | null;
            /** Message */
            message: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
        };
        /** ImportTaskPublic */
        ImportTaskPublic: {
            /** Id */
            id: number;
            /** Status */
            status: string;
            /** Source */
            source: string;
            /** Total Count */
            total_count: number;
            /** Done Count */
            done_count: number;
            /** Error */
            error: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** Finished At */
            finished_at: string | null;
            /**
             * Counts
             * @default {}
             */
            counts: {
                [key: string]: number;
            };
        };
        /** InvoiceDetail */
        InvoiceDetail: {
            /** Id */
            id: number;
            /** Status */
            status: string;
            /** Layout Type */
            layout_type: string;
            /** Invoice Type */
            invoice_type: string | null;
            /** Invoice Number */
            invoice_number: string | null;
            /** Invoice Code */
            invoice_code: string | null;
            /** Seller Name */
            seller_name: string | null;
            /** Issue Date */
            issue_date: string | null;
            /** Amount Cents */
            amount_cents: number | null;
            /** Tax Cents */
            tax_cents: number | null;
            /** Total Cents */
            total_cents: number | null;
            /** Buyer Name */
            buyer_name: string | null;
            /** Buyer Kind */
            buyer_kind: string;
            /** Category */
            category: string | null;
            /** Category Source */
            category_source: string | null;
            /** Remark */
            remark: string | null;
            /** User Id */
            user_id: number;
            /** User Name */
            user_name?: string | null;
            /**
             * Suspect Duplicate
             * @default false
             */
            suspect_duplicate: boolean;
            /** Locked By Batch Id */
            locked_by_batch_id: number | null;
            /** Locked Batch No */
            locked_batch_no?: string | null;
            /** Red Flushed At */
            red_flushed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** File Kinds */
            file_kinds?: string[];
            /** Seller Tax No */
            seller_tax_no: string | null;
            /** Buyer Tax No */
            buyer_tax_no: string | null;
            /** Total In Words */
            total_in_words: string | null;
            /** Parse Method */
            parse_method: string;
            /** Reviewed By */
            reviewed_by: number | null;
            /** Reviewed At */
            reviewed_at: string | null;
            /** Extra */
            extra: {
                [key: string]: unknown;
            };
            /** Items */
            items: components["schemas"]["InvoiceItemPublic"][];
            /** Files */
            files: components["schemas"]["InvoiceFilePublic"][];
            /** Reviewer Name */
            reviewer_name?: string | null;
        };
        /**
         * InvoiceFields
         * @description 票面内容。读不出、还没填的字段是 None。
         */
        InvoiceFields: {
            /** Invoice Type */
            invoice_type?: string | null;
            /** Invoice Number */
            invoice_number?: string | null;
            /** Invoice Code */
            invoice_code?: string | null;
            /** Seller Name */
            seller_name?: string | null;
            /** Seller Tax No */
            seller_tax_no?: string | null;
            /** Buyer Name */
            buyer_name?: string | null;
            /** Buyer Tax No */
            buyer_tax_no?: string | null;
            /** Issue Date */
            issue_date?: string | null;
            /** Amount Cents */
            amount_cents?: number | null;
            /** Tax Cents */
            tax_cents?: number | null;
            /** Total Cents */
            total_cents?: number | null;
            /** Total In Words */
            total_in_words?: string | null;
            /** Items */
            items?: components["schemas"]["InvoiceItemFields"][];
            /** Extra */
            extra?: {
                [key: string]: unknown;
            };
        };
        /** InvoiceFilePublic */
        InvoiceFilePublic: {
            /** Id */
            id: number;
            /** Kind */
            kind: string;
            /** File Size Bytes */
            file_size_bytes: number;
            /** Page Count */
            page_count: number | null;
            /** Page Width Mm */
            page_width_mm: number | null;
            /** Page Height Mm */
            page_height_mm: number | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
        };
        /** InvoiceIdsIn */
        InvoiceIdsIn: {
            /** Invoice Ids */
            invoice_ids?: number[];
        };
        /** InvoiceItemFields */
        InvoiceItemFields: {
            /** Name */
            name: string;
            /** Tax Category */
            tax_category?: string | null;
            /** Tax Code */
            tax_code?: string | null;
            /** Spec */
            spec?: string | null;
            /** Quantity */
            quantity?: number | string | null;
            /** Unit Price */
            unit_price?: number | string | null;
            /** Tax Rate */
            tax_rate?: string | null;
            /** Amount Cents */
            amount_cents: number;
            /** Tax Cents */
            tax_cents: number;
            /** Extra */
            extra?: {
                [key: string]: unknown;
            };
        };
        /** InvoiceItemPublic */
        InvoiceItemPublic: {
            /** Name */
            name: string;
            /** Tax Category */
            tax_category?: string | null;
            /** Tax Code */
            tax_code?: string | null;
            /** Spec */
            spec?: string | null;
            /** Quantity */
            quantity?: string | null;
            /** Unit Price */
            unit_price?: string | null;
            /** Tax Rate */
            tax_rate?: string | null;
            /** Amount Cents */
            amount_cents: number;
            /** Tax Cents */
            tax_cents: number;
            /** Extra */
            extra?: {
                [key: string]: unknown;
            };
            /** Id */
            id: number;
            /** Line No */
            line_no: number;
            /** Total Cents */
            total_cents: number;
        };
        /**
         * InvoiceStatusCounts
         * @description 发票池页面顶部的数字：各种状态各有多少张。
         */
        InvoiceStatusCounts: {
            /** Pending Review */
            pending_review: number;
            /** Available */
            available: number;
            /** Draft Locked */
            draft_locked: number;
            /** Submitted Locked */
            submitted_locked: number;
            /** Reimbursed */
            reimbursed: number;
            /** Held */
            held: number;
        };
        /**
         * InvoiceSummary
         * @description 列表里的一行。
         */
        InvoiceSummary: {
            /** Id */
            id: number;
            /** Status */
            status: string;
            /** Layout Type */
            layout_type: string;
            /** Invoice Type */
            invoice_type: string | null;
            /** Invoice Number */
            invoice_number: string | null;
            /** Invoice Code */
            invoice_code: string | null;
            /** Seller Name */
            seller_name: string | null;
            /** Issue Date */
            issue_date: string | null;
            /** Amount Cents */
            amount_cents: number | null;
            /** Tax Cents */
            tax_cents: number | null;
            /** Total Cents */
            total_cents: number | null;
            /** Buyer Name */
            buyer_name: string | null;
            /** Buyer Kind */
            buyer_kind: string;
            /** Category */
            category: string | null;
            /** Category Source */
            category_source: string | null;
            /** Remark */
            remark: string | null;
            /** User Id */
            user_id: number;
            /** User Name */
            user_name?: string | null;
            /**
             * Suspect Duplicate
             * @default false
             */
            suspect_duplicate: boolean;
            /** Locked By Batch Id */
            locked_by_batch_id: number | null;
            /** Locked Batch No */
            locked_batch_no?: string | null;
            /** Red Flushed At */
            red_flushed_at: string | null;
            /**
             * Created At
             * Format: date-time
             */
            created_at: string;
            /** File Kinds */
            file_kinds?: string[];
        };
        /** InvoiceUpdate */
        InvoiceUpdate: {
            /** Category */
            category?: string | null;
            /** Remark */
            remark?: string | null;
            /** Buyer Kind */
            buyer_kind?: string | null;
        };
        /** LoginRequest */
        LoginRequest: {
            /** Username */
            username: string;
            /** Password */
            password: string;
        };
        /** LoginResponse */
        LoginResponse: {
            /** Access Token */
            access_token: string;
            /**
             * Token Type
             * @default bearer
             */
            token_type: string;
            /** Expires In */
            expires_in: number;
            user: components["schemas"]["UserPublic"];
        };
        /** MergedPdfIn */
        MergedPdfIn: {
            /**
             * Layout
             * @default 2up
             */
            layout: string;
            /**
             * Tags
             * @default false
             */
            tags: boolean;
        };
        /** MonthlyImport */
        MonthlyImport: {
            /** Month */
            month: string;
            /** Count */
            count: number;
        };
        /** PageResult[AiModelPublic] */
        PageResult_AiModelPublic_: {
            /** Items */
            items: components["schemas"]["AiModelPublic"][];
            /** Total */
            total: number;
        };
        /** PageResult[AuditLogItem] */
        PageResult_AuditLogItem_: {
            /** Items */
            items: components["schemas"]["AuditLogItem"][];
            /** Total */
            total: number;
        };
        /** PageResult[BatchOutputOut] */
        PageResult_BatchOutputOut_: {
            /** Items */
            items: components["schemas"]["BatchOutputOut"][];
            /** Total */
            total: number;
        };
        /** PageResult[BatchSummary] */
        PageResult_BatchSummary_: {
            /** Items */
            items: components["schemas"]["BatchSummary"][];
            /** Total */
            total: number;
        };
        /** PageResult[ImportItemPublic] */
        PageResult_ImportItemPublic_: {
            /** Items */
            items: components["schemas"]["ImportItemPublic"][];
            /** Total */
            total: number;
        };
        /** PageResult[InvoiceSummary] */
        PageResult_InvoiceSummary_: {
            /** Items */
            items: components["schemas"]["InvoiceSummary"][];
            /** Total */
            total: number;
        };
        /** PageResult[RulePublic] */
        PageResult_RulePublic_: {
            /** Items */
            items: components["schemas"]["RulePublic"][];
            /** Total */
            total: number;
        };
        /** PageResult[UserOption] */
        PageResult_UserOption_: {
            /** Items */
            items: components["schemas"]["UserOption"][];
            /** Total */
            total: number;
        };
        /** PageResult[UserWithStats] */
        PageResult_UserWithStats_: {
            /** Items */
            items: components["schemas"]["UserWithStats"][];
            /** Total */
            total: number;
        };
        /** PasswordReset */
        PasswordReset: {
            /** New Password */
            new_password: string;
        };
        /** PrintOffsetIn */
        PrintOffsetIn: {
            /** Voucher Type */
            voucher_type: string;
            /**
             * Printer Name
             * @default
             */
            printer_name: string;
            /** Offset X Mm */
            offset_x_mm: number;
            /** Offset Y Mm */
            offset_y_mm: number;
        };
        /** PrintOffsetOut */
        PrintOffsetOut: {
            /** Id */
            id: number;
            /** Voucher Type */
            voucher_type: string;
            /** Printer Name */
            printer_name: string;
            /** Offset X Mm */
            offset_x_mm: number;
            /** Offset Y Mm */
            offset_y_mm: number;
            /**
             * Updated At
             * Format: date-time
             */
            updated_at: string;
        };
        /** PrintOffsetsResult */
        PrintOffsetsResult: {
            /** Items */
            items: components["schemas"]["PrintOffsetOut"][];
            /** Total */
            total: number;
        };
        /** ReasonIn */
        ReasonIn: {
            /** Reason */
            reason: string;
        };
        /**
         * ReviewRequest
         * @description 复核：交回更正后的全部票面内容。
         */
        ReviewRequest: {
            fields: components["schemas"]["InvoiceFields"];
            /** Category */
            category?: string | null;
        };
        /**
         * RowIn
         * @description B2 明细表的一行。五类金额都是整数分，没填的按 0。
         */
        RowIn: {
            /** Row No */
            row_no: number;
            /**
             * Expense Date
             * Format: date
             */
            expense_date: string;
            /** Project */
            project: string;
            /**
             * Meal Cents
             * @default 0
             */
            meal_cents: number;
            /**
             * Lodging Cents
             * @default 0
             */
            lodging_cents: number;
            /**
             * Fuel Cents
             * @default 0
             */
            fuel_cents: number;
            /**
             * Transport Cents
             * @default 0
             */
            transport_cents: number;
            /**
             * Other Cents
             * @default 0
             */
            other_cents: number;
            /** Note */
            note?: string | null;
        };
        /** RowsIn */
        RowsIn: {
            /** Rows */
            rows?: components["schemas"]["RowIn"][];
            /** Meal Rate Cents */
            meal_rate_cents?: number | null;
            /** Meal Strategy */
            meal_strategy?: string | null;
            /** Paste Text */
            paste_text?: string | null;
        };
        /**
         * RuleDefaults
         * @description 业务规则的非敏感默认值（口径 C3）：全员登录可读，前端 A/B 模式统一读这里，
         *     不再对普通员工写死默认值。
         */
        RuleDefaults: {
            /** Meal Rate Cents */
            meal_rate_cents: number;
            /**
             * Meal Strategy
             * @enum {string}
             */
            meal_strategy: "A" | "B";
            /** Travel Rate Cents */
            travel_rate_cents: number;
        };
        /** RulePublic */
        RulePublic: {
            /** Key */
            key: string;
            /** Value */
            value: {
                [key: string]: unknown;
            };
            /** Description */
            description: string;
            /** Updated By */
            updated_by?: number | null;
            /** Updated By Name */
            updated_by_name?: string | null;
            /** Updated At */
            updated_at?: string | null;
        };
        /** SwapIn */
        SwapIn: {
            /** Invoice Ids */
            invoice_ids?: number[];
        };
        /**
         * TripIn
         * @description 差旅信息（金蝶差旅费报销单要用）。天数由服务端按起止日期算。
         */
        TripIn: {
            /** Start Date */
            start_date?: string | null;
            /** End Date */
            end_date?: string | null;
            /** Route */
            route?: string | null;
            /** Purpose */
            purpose?: string | null;
        };
        /** UnvoucheredIn */
        UnvoucheredIn: {
            /** Unvouchered */
            unvouchered: boolean;
        };
        /** UserCreate */
        UserCreate: {
            /** Username */
            username: string;
            /** Password */
            password: string;
            /** Name */
            name: string;
            /** Department */
            department?: string | null;
            /** Job Title */
            job_title?: string | null;
            /**
             * Role
             * @default employee
             */
            role: string;
            /**
             * Storage Quota Bytes
             * @default 1073741824
             */
            storage_quota_bytes: number;
        };
        /**
         * UserOption
         * @description 按人筛选下拉用的最小用户简表（QA-E3）：财务和管理员可读，不暴露配额/用量/密码状态。
         */
        UserOption: {
            /** Id */
            id: number;
            /** Username */
            username: string;
            /** Name */
            name: string;
            /** Is Active */
            is_active: boolean;
        };
        /** UserPublic */
        UserPublic: {
            /** Id */
            id: number;
            /** Username */
            username: string;
            /** Name */
            name: string;
            /** Department */
            department?: string | null;
            /** Job Title */
            job_title?: string | null;
            /** Role */
            role: string;
            /** Storage Quota Bytes */
            storage_quota_bytes: number;
            /** Storage Used Bytes */
            storage_used_bytes: number;
            /** Must Change Password */
            must_change_password: boolean;
        };
        /** UserUpdate */
        UserUpdate: {
            /** Name */
            name?: string | null;
            /** Department */
            department?: string | null;
            /** Job Title */
            job_title?: string | null;
            /** Role */
            role?: string | null;
            /** Storage Quota Bytes */
            storage_quota_bytes?: number | null;
            /** Is Active */
            is_active?: boolean | null;
        };
        /**
         * UserWithStats
         * @description 后台账号列表里的一行：比别处多一个启用状态和发票数。
         */
        UserWithStats: {
            /** Id */
            id: number;
            /** Username */
            username: string;
            /** Name */
            name: string;
            /** Department */
            department?: string | null;
            /** Job Title */
            job_title?: string | null;
            /** Role */
            role: string;
            /** Storage Quota Bytes */
            storage_quota_bytes: number;
            /** Storage Used Bytes */
            storage_used_bytes: number;
            /** Must Change Password */
            must_change_password: boolean;
            /**
             * Is Active
             * @default true
             */
            is_active: boolean;
            /**
             * Invoice Count
             * @default 0
             */
            invoice_count: number;
        };
        /** ValidationError */
        ValidationError: {
            /** Location */
            loc: (string | number)[];
            /** Message */
            msg: string;
            /** Error Type */
            type: string;
            /** Input */
            input?: unknown;
            /** Context */
            ctx?: Record<string, never>;
        };
        /** VoucherIn */
        VoucherIn: {
            /** Voucher Type */
            voucher_type?: string | null;
            /**
             * Mode
             * @default blank
             */
            mode: string;
            /**
             * Offset X Mm
             * @default 0
             */
            offset_x_mm: number;
            /**
             * Offset Y Mm
             * @default 0
             */
            offset_y_mm: number;
            /** Printer Name */
            printer_name?: string | null;
        };
    };
    responses: never;
    parameters: never;
    requestBodies: never;
    headers: never;
    pathItems: never;
}
export type $defs = Record<string, never>;
export interface operations {
    health_api_v1_health_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    rule_defaults_api_v1_rules_defaults_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RuleDefaults"];
                };
            };
        };
    };
    login_api_v1_auth_login_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["LoginRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LoginResponse"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    refresh_api_v1_auth_refresh_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["LoginResponse"];
                };
            };
        };
    };
    logout_api_v1_auth_logout_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
        };
    };
    me_api_v1_auth_me_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserPublic"];
                };
            };
        };
    };
    change_password_api_v1_auth_change_password_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ChangePasswordRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_users_api_v1_admin_users_get: {
        parameters: {
            query?: {
                q?: string | null;
                role?: string | null;
                is_active?: boolean | null;
                page?: number;
                page_size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_UserWithStats_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_user_api_v1_admin_users_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UserCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserPublic"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_user_api_v1_admin_users__user_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UserUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["UserPublic"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    reset_password_api_v1_admin_users__user_id__reset_password_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                user_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PasswordReset"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": {
                        [key: string]: unknown;
                    };
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_rules_api_v1_admin_rules_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_RulePublic_"];
                };
            };
        };
    };
    set_rule_api_v1_admin_rules__key__put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                key: string;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": {
                    [key: string]: unknown;
                };
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["RulePublic"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_import_api_v1_imports_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_create_import_api_v1_imports_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            202: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportTaskPublic"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_import_api_v1_imports__task_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                task_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["ImportTaskPublic"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_import_items_api_v1_imports__task_id__items_get: {
        parameters: {
            query?: {
                result?: string | null;
                page?: number;
                page_size?: number;
            };
            header?: never;
            path: {
                task_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_ImportItemPublic_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    import_events_api_v1_imports__task_id__events_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                task_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_invoices_api_v1_invoices_get: {
        parameters: {
            query?: {
                q?: string | null;
                status?: string | null;
                category?: string | null;
                buyer_kind?: string | null;
                date_from?: string | null;
                date_to?: string | null;
                user_id?: number | null;
                sort?: string;
                page?: number;
                page_size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_InvoiceSummary_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    invoice_summary_api_v1_invoices_summary_get: {
        parameters: {
            query?: {
                user_id?: number | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvoiceStatusCounts"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_invoice_api_v1_invoices__invoice_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                invoice_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvoiceDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_invoice_api_v1_invoices__invoice_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                invoice_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_invoice_api_v1_invoices__invoice_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                invoice_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["InvoiceUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvoiceDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_invoice_file_api_v1_invoices__invoice_id__file_get: {
        parameters: {
            query?: {
                kind?: string;
            };
            header?: never;
            path: {
                invoice_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    similar_invoices_api_v1_invoices__invoice_id__similar_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                invoice_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_InvoiceSummary_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    review_invoice_api_v1_invoices__invoice_id__review_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                invoice_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReviewRequest"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["InvoiceDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_batches_api_v1_batches_get: {
        parameters: {
            query?: {
                status?: string | null;
                voucher_type?: string | null;
                source_mode?: string | null;
                date_from?: string | null;
                date_to?: string | null;
                user_id?: number | null;
                page?: number;
                page_size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_BatchSummary_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    create_batch_api_v1_batches_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BatchCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    get_batch_api_v1_batches__batch_id__get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_batch_api_v1_batches__batch_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_batch_api_v1_batches__batch_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["BatchUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    add_invoices_api_v1_batches__batch_id__invoices_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["InvoiceIdsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    remove_invoice_api_v1_batches__batch_id__invoices__invoice_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
                invoice_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    replace_allowances_api_v1_batches__batch_id__allowances_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AllowancesIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    replace_rows_api_v1_batches__batch_id__rows_put: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["RowsIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    rematch_api_v1_batches__batch_id__match_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    candidates_api_v1_batches__batch_id__cells__cell_id__candidates_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
                cell_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["CandidatesResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    swap_api_v1_batches__batch_id__cells__cell_id__swap_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
                cell_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["SwapIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    unvouchered_api_v1_batches__batch_id__cells__cell_id__unvouchered_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
                cell_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["UnvoucheredIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    submit_api_v1_batches__batch_id__submit_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    withdraw_api_v1_batches__batch_id__withdraw_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    return_batch_api_v1_batches__batch_id__return_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReasonIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    archive_api_v1_batches__batch_id__archive_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    unarchive_api_v1_batches__batch_id__unarchive_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["ReasonIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["BatchDetail"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    merged_pdf_api_v1_batches__batch_id__outputs_merged_pdf_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["MergedPdfIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    detail_xlsx_api_v1_batches__batch_id__outputs_detail_xlsx_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["DetailXlsxIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    voucher_api_v1_batches__batch_id__outputs_voucher_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: {
            content: {
                "application/json": components["schemas"]["VoucherIn"] | null;
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": unknown;
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_outputs_api_v1_batches__batch_id__outputs_get: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                batch_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_BatchOutputOut_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_print_offsets_api_v1_print_offsets_get: {
        parameters: {
            query?: {
                voucher_type?: string | null;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrintOffsetsResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    save_print_offset_api_v1_print_offsets_put: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["PrintOffsetIn"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PrintOffsetOut"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_ai_models_api_v1_admin_ai_models_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_AiModelPublic_"];
                };
            };
        };
    };
    create_ai_model_api_v1_admin_ai_models_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiModelCreate"];
            };
        };
        responses: {
            /** @description Successful Response */
            201: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiModelPublic"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    delete_ai_model_api_v1_admin_ai_models__model_id__delete: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            204: {
                headers: {
                    [name: string]: unknown;
                };
                content?: never;
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    update_ai_model_api_v1_admin_ai_models__model_id__patch: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: number;
            };
            cookie?: never;
        };
        requestBody: {
            content: {
                "application/json": components["schemas"]["AiModelUpdate"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiModelPublic"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    test_ai_model_api_v1_admin_ai_models__model_id__test_post: {
        parameters: {
            query?: never;
            header?: never;
            path: {
                model_id: number;
            };
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiModelTestResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_ai_usage_api_v1_admin_ai_usage_get: {
        parameters: {
            query?: {
                date_from?: string | null;
                date_to?: string | null;
                user_id?: number | null;
                model_config_id?: number | null;
                ok?: boolean | null;
                page?: number;
                page_size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AiUsagePage"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    list_audit_logs_api_v1_admin_audit_logs_get: {
        parameters: {
            query?: {
                actor_id?: number | null;
                action?: string | null;
                entity_type?: string | null;
                entity_id?: number | null;
                date_from?: string | null;
                date_to?: string | null;
                page?: number;
                page_size?: number;
            };
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_AuditLogItem_"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
    admin_stats_api_v1_admin_stats_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["AdminStats"];
                };
            };
        };
    };
    list_user_options_api_v1_admin_user_options_get: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody?: never;
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["PageResult_UserOption_"];
                };
            };
        };
    };
    history_import_api_v1_admin_history_import_post: {
        parameters: {
            query?: never;
            header?: never;
            path?: never;
            cookie?: never;
        };
        requestBody: {
            content: {
                "multipart/form-data": components["schemas"]["Body_history_import_api_v1_admin_history_import_post"];
            };
        };
        responses: {
            /** @description Successful Response */
            200: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HistoryImportResult"];
                };
            };
            /** @description Validation Error */
            422: {
                headers: {
                    [name: string]: unknown;
                };
                content: {
                    "application/json": components["schemas"]["HTTPValidationError"];
                };
            };
        };
    };
}

