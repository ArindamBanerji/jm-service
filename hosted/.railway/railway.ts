import { defineRailway, github, preserve, project, service } from "railway/iac";
// This repository manages only its own resources in the environment. Other
// repositories export their own partial name.
// See https://docs.railway.com/infrastructure-as-code#multi-repo-projects
export const partial = "jm-service";
export default defineRailway(() => {
  const jmService = service("jm-service", {
    source: github("ArindamBanerji/jm-service", { branch: "main", checkSuites: false }),
    build: { buildEnvironment: "V3", builder: "DOCKERFILE", dockerfilePath: "Dockerfile" },
    healthcheck: "/v1/health",
    healthcheckTimeout: 120,
    replicas: { "iad": 1 },
    domains: ["dlj.dakshineshwari.net"],
    env: { ADMIN_API_KEY: preserve(), API_KEY_SALT: preserve(), CORS_ORIGINS: preserve(), CURSOR_SIGNING_KEY: preserve(), DATABASE_URL: preserve(), DLJ_IMAGE_PROJECTS_ENABLED: preserve(), DLJ_INLINE_IMAGES_ENABLED: preserve(), DLJ_JOURNAL_CHECKPOINT_DIR: preserve(), DLJ_TENANT_ERASURE_JOURNAL: preserve(), DLJ_WITHDRAWAL_JOURNAL: preserve(), DRIFT_DETECTION_ENABLED: preserve(), ENTITY_MEMORY_ENABLED: preserve(), ENVIRONMENT: preserve(), HOOK_ENCRYPTION_KEY: preserve(), JM_DB_SCHEMA: preserve(), JM_DEBUG: preserve(), JM_ENV: preserve(), JM_FREE_MAX_SPACES: preserve(), JM_HOSTED_ENABLED: preserve(), JM_PURGE_JOURNAL_URL: preserve(), JM_RATE_LIMIT_EXEMPT_KEYS: preserve(), JM_TEST_KEY_1: preserve(), JM_TEST_KEY_2: preserve(), JM_TEST_KEY_3: preserve(), JM_TEST_KEY_4: preserve(), JM_VERIFY_DEBUG: preserve(), KEY_PEPPER: preserve(), MIN_CHARGE_CENTS: preserve(), OPERATOR_TOKEN: preserve(), PADDLE_API_KEY: preserve(), PADDLE_BUSINESS_PRICE_ID: preserve(), PADDLE_FREE_PRICE_ID: preserve(), PADDLE_PRICE_MAP: preserve(), PADDLE_PRO_PRICE_ID: preserve(), PADDLE_SANDBOX: preserve(), PADDLE_SCALE_PRICE_ID: preserve(), PADDLE_STARTER_PRICE_ID: preserve(), PADDLE_WEBHOOK_SECRET: preserve(), PUBLIC_BASE_URL: preserve(), RESEND_API_KEY: preserve(), UVICORN_FORWARDED_ALLOW_IPS: preserve(), WEBHOOK_ENCRYPTION_KEY: preserve(), ZDR_MASTER_KEY: preserve() },
  });

  return project("artistic-balance", {
    variables: { managed: true },
    resources: [jmService],
  });
});
