import type { AactConfig, RuleDefinition } from "aact";

const databaseAccessRule: RuleDefinition = {
  name: "databaseAccess",
  description: "Only backend, scheduler and migrations may access PostgreSQL",
  rationale:
    "The Mini App and bot must use backend HTTP contracts. The backend, its scheduler process and the one-shot migration process are the only database clients.",
  check(model) {
    const databaseNames = new Set(
      Object.values(model.elements)
        .filter((element) => element.kind === "ContainerDb")
        .map((element) => element.name),
    );
    const allowedClients = new Set(["backend", "scheduler", "migrate"]);

    return Object.values(model.elements).flatMap((element) =>
      element.relations
        .filter((relation) => databaseNames.has(relation.to) && !allowedClients.has(element.name))
        .map((relation) => ({
          target: element.name,
          targetKind: "element" as const,
          message: `${element.label} must use the backend API instead of accessing ${relation.to}`,
          ...(relation.sourceLocation ? { sourceLocation: relation.sourceLocation } : {}),
        })),
    );
  },
};

const config: AactConfig = {
  source: "./architecture.dsl",
  customRules: [databaseAccessRule],
  rules: {
    acyclic: true,
    acl: true,
  },
};

export default config;
