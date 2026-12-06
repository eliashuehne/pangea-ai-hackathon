import { useParams } from "react-router";
import { Twin } from "@/twin/Twin";
import "@/twin/twin.css";

// Full-screen route without the app shell: the 3D twin of one project.
export function TwinRoute() {
  const { id = "" } = useParams();
  return <Twin project={id} />;
}
