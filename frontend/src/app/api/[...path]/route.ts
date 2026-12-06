import { NextRequest, NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

function resolveBackendOrigin(): string {
  const raw =
    process.env.BACKEND_URL ||
    process.env.NEXT_PUBLIC_API_URL ||
    "http://localhost:8000";
  try {
    return new URL(raw).origin;
  } catch {
    return raw.replace(/\/+$/, "");
  }
}

async function proxy(
  req: NextRequest,
  context: { params: { path: string[] } }
): Promise<NextResponse> {
  const origin = resolveBackendOrigin();
  const segments = context.params.path ?? [];
  const hadTrailingSlash = req.nextUrl.pathname.endsWith("/") && segments.length > 0;
  const targetPath = `/${segments.join("/")}${hadTrailingSlash ? "/" : ""}`;
  const targetUrl = `${origin}${targetPath}${req.nextUrl.search}`;

  const headers = new Headers();
  const contentType = req.headers.get("content-type");
  const authorization = req.headers.get("authorization");
  const accept = req.headers.get("accept");
  const xff = req.headers.get("x-forwarded-for");
  const realIp = req.headers.get("x-real-ip");
  const originHeader = req.headers.get("origin");
  const refererHeader = req.headers.get("referer");
  const secFetchSite = req.headers.get("sec-fetch-site");
  const userAgent = req.headers.get("user-agent");
  if (contentType) headers.set("content-type", contentType);
  if (authorization) headers.set("authorization", authorization);
  if (accept) headers.set("accept", accept);
  if (xff) headers.set("x-forwarded-for", xff);
  if (realIp) headers.set("x-real-ip", realIp);
  if (originHeader) {
    headers.set("origin", originHeader);
  } else if (secFetchSite === "same-origin" || refererHeader) {
    headers.set("origin", req.nextUrl.origin);
  }
  if (refererHeader) headers.set("referer", refererHeader);
  if (secFetchSite) headers.set("sec-fetch-site", secFetchSite);
  if (userAgent) headers.set("user-agent", userAgent);

  const method = req.method.toUpperCase();
  const body =
    method === "GET" || method === "HEAD" ? undefined : await req.arrayBuffer();

  try {
    const upstream = await fetch(targetUrl, {
      method,
      headers,
      body,
      redirect: "manual",
    });

    const resHeaders = new Headers();
    const upContentType = upstream.headers.get("content-type");
    const upDisposition = upstream.headers.get("content-disposition");
    if (upContentType) resHeaders.set("content-type", upContentType);
    if (upDisposition) resHeaders.set("content-disposition", upDisposition);

    if (upstream.status === 204 || upstream.status === 304) {
      return new NextResponse(null, { status: upstream.status, headers: resHeaders });
    }

    return new NextResponse(upstream.body, {
      status: upstream.status,
      headers: resHeaders,
    });
  } catch (err) {
    console.error(`[api-proxy] Failed to reach ${targetUrl}:`, err);
    return NextResponse.json(
      { detail: "The server is restarting or busy. Your saved jobs are safe. Try again in a minute." },
      { status: 502 }
    );
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
export const OPTIONS = proxy;
