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
}
export type webhooks = Record<string, never>;
export interface components {
    schemas: {
        /** Body_create_import_api_v1_imports_post */
        Body_create_import_api_v1_imports_post: {
            /** Files */
            files: string[];
        };
        /** ChangePasswordRequest */
        ChangePasswordRequest: {
            /** Old Password */
            old_password: string;
            /** New Password */
            new_password: string;
        };
        /** HTTPValidationError */
        HTTPValidationError: {
            /** Detail */
            detail?: components["schemas"]["ValidationError"][];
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
        /**
         * ReviewRequest
         * @description 复核：交回更正后的全部票面内容。
         */
        ReviewRequest: {
            fields: components["schemas"]["InvoiceFields"];
            /** Category */
            category?: string | null;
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
}

