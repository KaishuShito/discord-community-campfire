import { Container } from "@cloudflare/containers";

interface Env {
  CAMPFIRE_CONTAINER: DurableObjectNamespace<CampfireContainer>;
  CAMPFIRE_DISCORD_TOKEN: string;
  CAMPFIRE_GUILD_ID: string;
  CAMPFIRE_CHANNEL_ID: string;
}

export class CampfireContainer extends Container {
  defaultPort = 8080;
  sleepAfter = "10m";

  override async onActivityExpired(): Promise<void> {
    // Discord Gateway is intentionally persistent. Not stopping here renews
    // the activity timer; the Cron trigger independently probes health.
    console.log("Keeping Discord Gateway container awake");
  }
}

async function primaryContainer(env: Env) {
  const container = env.CAMPFIRE_CONTAINER.getByName("primary");
  await container.startAndWaitForPorts({
    startOptions: {
      envVars: {
        CAMPFIRE_DISCORD_TOKEN: env.CAMPFIRE_DISCORD_TOKEN,
        CAMPFIRE_GUILD_ID: env.CAMPFIRE_GUILD_ID,
        CAMPFIRE_CHANNEL_ID: env.CAMPFIRE_CHANNEL_ID,
        CAMPFIRE_DEBOUNCE_SECONDS: "15",
        CAMPFIRE_DECAY_HALF_LIFE_SECONDS: "900",
        CAMPFIRE_DECAY_REFRESH_SECONDS: "60",
        CAMPFIRE_SEED_HISTORY_HOURS: "6"
      }
    }
  });
  return container;
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const url = new URL(request.url);
    if (url.pathname !== "/health" && url.pathname !== "/start") {
      return Response.json({
        service: "discord-community-campfire",
        endpoints: ["/health", "/start"]
      });
    }
    const container = await primaryContainer(env);
    return container.fetch(new Request("http://container/health"));
  },

  async scheduled(
    _controller: ScheduledController,
    env: Env,
    _ctx: ExecutionContext
  ): Promise<void> {
    const container = await primaryContainer(env);
    const response = await container.fetch(new Request("http://container/health"));
    if (!response.ok) {
      console.error("Campfire container health check failed", response.status);
    }
  }
};
