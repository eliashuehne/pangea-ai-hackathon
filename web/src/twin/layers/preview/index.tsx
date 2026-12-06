// The project gallery's preview image. Draws nothing and has no switch.
//
// The first time a project's twin opens on its current revision without a city-center preview, and again once per
// deployed build (the stored thumbnail_build differs from GIT_SHA), so the preview follows the current look, this layer waits until the
// scene is ready (<body data-ready="1">, set by Twin.tsx) and a few seconds more, copies one drawn frame of the
// canvas right after it is rendered, crops it to 16:10 and sends it to PUT /api/v1/projects/{id}/thumbnail.
// The API keeps it as the asset "thumbnail" of that revision; the gallery on / shows it. A link with query
// parameters (recordings, tours, a chosen place or look) never captures, so the preview is the plain start view.

import { addAfterEffect, useThree } from "@react-three/fiber";
import { useEffect } from "react";
import { GIT_SHA } from "@/lib/buildInfo";
import type { LayerContext, LayerDef } from "../types";

const SETTLE_MS = 4000;
const WIDTH = 960;
const HEIGHT = 600;

interface ProjectSummary {
  id: string;
  revision: number | null;
  thumbnail?: string | null;
  thumbnail_build?: string | null;
}

async function revisionNeedingPreview(project: string, signal: AbortSignal): Promise<number | null> {
  const response = await fetch("/api/v1/projects", { signal, headers: { Accept: "application/json" } });
  if (!response.ok) return null;
  const body = (await response.json()) as { projects: ProjectSummary[] };
  const found = body.projects.find((p) => p.id === project);
  if (!found || found.revision == null) return null;
  // A city-center preview from this build is current; anything else is recaptured.
  if (found.thumbnail?.includes("&view=city-center") && (GIT_SHA === "dev" || found.thumbnail_build === GIT_SHA)) return null;
  return found.revision;
}

function whenReady(signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const check = () => {
      if (signal.aborted) return reject(new Error("aborted"));
      if (document.body.dataset.ready === "1") return resolve();
      setTimeout(check, 500);
    };
    check();
  });
}

/** Copies the frame drawn in this animation frame, cropped to WIDTH x HEIGHT around its centre. */
function grabFrame(source: HTMLCanvasElement): Promise<HTMLCanvasElement> {
  return new Promise((resolve) => {
    const off = addAfterEffect(() => {
      off();
      const out = document.createElement("canvas");
      out.width = WIDTH;
      out.height = HEIGHT;
      const scale = Math.max(WIDTH / source.width, HEIGHT / source.height);
      const w = WIDTH / scale;
      const h = HEIGHT / scale;
      out.getContext("2d")?.drawImage(source, (source.width - w) / 2, (source.height - h) / 2, w, h, 0, 0, WIDTH, HEIGHT);
      resolve(out);
    });
  });
}

function encode(canvas: HTMLCanvasElement): Promise<Blob | null> {
  // Safari cannot encode WebP and returns PNG instead; JPEG is the smaller fallback.
  return new Promise((resolve) =>
    canvas.toBlob((webp) => {
      if (webp?.type === "image/webp") resolve(webp);
      else canvas.toBlob(resolve, "image/jpeg", 0.85);
    }, "image/webp", 0.82),
  );
}

function PreviewCapture({ project, target, previewPose, revision: renderedRevision }: LayerContext) {
  const gl = useThree((s) => s.gl);
  const get = useThree((s) => s.get);
  useEffect(() => {
    if (window.location.search || !previewPose) return;
    const abort = new AbortController();
    (async () => {
      const revision = await revisionNeedingPreview(project, abort.signal);
      if (revision === null || revision !== renderedRevision) return;
      await whenReady(abort.signal);
      await new Promise((r) => setTimeout(r, SETTLE_MS));
      if (abort.signal.aborted || get().camera.position.distanceTo(previewPose.pos) > 1 ||
          target.current.distanceTo(previewPose.target) > 1) return;
      const image = await encode(await grabFrame(gl.domElement));
      if (!image || abort.signal.aborted) return;
      await fetch(`/api/v1/projects/${encodeURIComponent(project)}/thumbnail?view=city-center&revision=${revision}&build=${encodeURIComponent(GIT_SHA)}`, {
        method: "PUT",
        signal: abort.signal,
        headers: { "Content-Type": image.type },
        body: image,
      });
    })().catch(() => {
      // A missing preview only leaves the placeholder in the gallery.
    });
    return () => abort.abort();
  }, [project, gl, get, target, previewPose, renderedRevision]);
  return null;
}

const layer: LayerDef = { id: "preview", order: 1000, Scene: PreviewCapture };
export default layer;
