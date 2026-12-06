import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createBrowserRouter, Navigate, RouterProvider, useParams } from "react-router";
import { Toaster } from "@/components/ui/sonner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ApiError } from "./api/client";
import { Layout } from "./Layout";
import { NotFoundRoute } from "./routes/NotFoundRoute";
import { NewProjectRoute } from "./routes/NewProjectRoute";
import { ProjectsRoute } from "./routes/ProjectsRoute";
import { SettingsRoute } from "./routes/SettingsRoute";
import { AppSettingsRoute } from "./routes/AppSettingsRoute";
import { TwinRoute } from "./routes/TwinRoute";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // A 4xx answer (unknown project, wrong state) does not change on retry.
      retry: (count, error) => !(error instanceof ApiError && error.status < 500) && count < 1,
      refetchOnWindowFocus: false,
    },
  },
});

// The twin route sits outside Layout: it renders full screen without page chrome.
const router = createBrowserRouter([
  {
    element: <Layout />,
    children: [
      { path: "/", element: <ProjectsRoute /> },
      { path: "/new", element: <NewProjectRoute /> },
      { path: "/settings", element: <AppSettingsRoute /> },
      { path: "/projects/:id/settings", element: <SettingsRoute /> },
      { path: "*", element: <NotFoundRoute /> },
    ],
  },
  // The project data page moved into the viewer as a side panel.
  { path: "/projects/:id/data", element: <ProjectDataRedirect /> },
  { path: "/projects/:id", element: <TwinRoute /> },
  { path: "/projects/:id/twin", element: <TwinRoute /> },
]);

function ProjectDataRedirect() {
  const { id = "" } = useParams();
  return <Navigate to={{ pathname: `/projects/${encodeURIComponent(id)}`, search: "?panel=data" }} replace />;
}

export function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <TooltipProvider delayDuration={150}>
        <RouterProvider router={router} />
        <Toaster position="bottom-right" richColors closeButton />
      </TooltipProvider>
    </QueryClientProvider>
  );
}
