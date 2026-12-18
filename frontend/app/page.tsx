import { Workspace } from "../components/workspace";

export const dynamic = "force-dynamic";

export default function Page() {
  const mailPort = Number(process.env.MEDIMATCH_LOCAL_MAIL_PORT ?? "");
  const localInbox = Number.isInteger(mailPort) && mailPort > 0 && mailPort <= 65535
    ? `http://localhost:${mailPort}`
    : undefined;
  return <Workspace localInbox={localInbox} syntheticOnly={process.env.MEDIMATCH_SYNTHETIC_ONLY === "true"}
    publicDemo={process.env.MEDIMATCH_PUBLIC_DEMO === "true"} />;
}
