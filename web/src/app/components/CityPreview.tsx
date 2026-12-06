import { useState } from "react";
import { cn } from "@/lib/utils";
import { cityPhotoUrl } from "../api/client";
import { useCityPhoto } from "../api/hooks";

interface CityPreviewProps {
  projectId: string;
  name: string;
  /** The coarsest photo of the project's `ortho` city part, wide enough for a plate. */
  className?: string;
  position?: string;
  eager?: boolean;
}

// Shows the whole city on the coarsest aerial photo the import stored (PNOA for Spain,
// Sentinel-2 elsewhere). A project without a built city part keeps the muted surface.
export function CityPreview({ projectId, name, className, position = "50% 45%", eager = false }: CityPreviewProps) {
  const photo = useCityPhoto(projectId, true);
  const [failed, setFailed] = useState(false);

  if (!photo.data || failed) {
    return <div className="bg-muted size-full" aria-hidden />;
  }

  return (
    <img
      src={cityPhotoUrl(projectId, photo.data.file)}
      alt={`Aerial image of ${name}`}
      loading={eager ? "eager" : "lazy"}
      decoding="async"
      fetchPriority={eager ? "high" : "auto"}
      onError={() => setFailed(true)}
      style={{ objectPosition: position }}
      className={cn("size-full object-cover", className)}
    />
  );
}
