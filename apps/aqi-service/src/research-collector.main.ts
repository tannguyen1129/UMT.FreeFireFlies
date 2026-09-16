import { NestFactory } from "@nestjs/core";
import { ResearchCollectorModule } from "./research-collector.module";
import { runBackfillCommand } from "./backfill/backfill-air-quality";

async function bootstrap() {
  if (process.argv[2] === "backfill-air-quality") {
    await runBackfillCommand(process.argv.slice(3));
    return;
  }

  const app = await NestFactory.create(ResearchCollectorModule);
  app.enableShutdownHooks();
  const host = process.env.HEALTH_HOST || "0.0.0.0";
  const port = Number(process.env.HEALTH_PORT || 3002);
  await app.listen(port, host);
}

bootstrap().catch((error) => {
  const message = error instanceof Error ? error.message : String(error);
  console.error(JSON.stringify({ event: "process_failed", message }));
  process.exitCode = 1;
});
