import { createClient } from "npm:@supabase/supabase-js@2.49.4";

const expectedDigest = "__STUDIO_BROKER_DIGEST__";
const encoder = new TextEncoder();
const bucket = "twnn-studio";
const uuid = "[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}";
const folder = new RegExp(`^studio/${uuid}(?:/${uuid})?$`);
const object = new RegExp(`^studio/${uuid}/${uuid}/(?:original|(?:source|master|lead|highs|lows|doubles|harmonies|adlibs|instrumental)\\.wav|vocal-[a-f0-9]{32}\\.wav|master\\.mp3)(?:\\.part-[0-9]{3}|\\.parts\\.json)?$`);

async function authorized(req: Request) {
  const token = req.headers.get("authorization") ?? "";
  if (!/^Bearer [A-Za-z0-9_-]{43}$/.test(token)) return false;
  const bytes = new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(token.slice(7))));
  const digest = Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
  let difference = digest.length ^ expectedDigest.length;
  for (let i = 0; i < digest.length; i++) {
    difference |= digest.charCodeAt(i) ^ expectedDigest.charCodeAt(i);
  }
  return difference === 0;
}

Deno.serve(async (req) => {
  if (req.method !== "POST" || !(await authorized(req))) {
    return Response.json({ error: "Unauthorized" }, { status: 401 });
  }

  try {
    const { operation, key } = await req.json();
    const client = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!);
    const storage = client.storage.from(bucket);
    if (typeof key !== "string") return Response.json({ error: "Invalid path" }, { status: 400 });

    if (operation === "remove" && folder.test(key)) {
      const paths: string[] = [];
      async function collect(prefix: string) {
        for (let offset = 0; ; offset += 100) {
          const { data, error } = await storage.list(prefix, { limit: 100, offset, sortBy: { column: "name", order: "asc" } });
          if (error) throw error;
          for (const item of data) {
            const path = `${prefix}/${item.name}`;
            if (item.id && object.test(path)) paths.push(path);
            if (!item.id && key.split("/").length === 2 && folder.test(path) && path !== key) await collect(path);
          }
          if (data.length < 100) break;
        }
      }
      await collect(key);
      for (let start = 0; start < paths.length; start += 100) {
        const { error } = await storage.remove(paths.slice(start, start + 100));
        if (error) throw error;
      }
      return Response.json({ removed: paths.length });
    }

    if (object.test(key) && operation === "upload") {
      const { data, error } = await storage.createSignedUploadUrl(key);
      if (error) throw error;
      return Response.json({ url: data.signedUrl });
    }

    if (object.test(key) && operation === "download") {
      const separator = key.lastIndexOf("/");
      const name = key.slice(separator + 1);
      const result = await storage.list(key.slice(0, separator), { search: name, limit: 100 });
      if (result.error) throw result.error;
      if (!result.data.some((item) => item.name === name && item.id)) {
        return Response.json({ error: "Object not found" }, { status: 404 });
      }
      const { data, error } = await storage.createSignedUrl(key, 60);
      if (error) throw error;
      return Response.json({ url: data.signedUrl });
    }

    return Response.json({ error: "Invalid storage request" }, { status: 400 });
  } catch {
    return Response.json({ error: "Storage operation failed" }, { status: 502 });
  }
});
