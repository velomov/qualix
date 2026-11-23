import { useMe } from "../api/queries";

export interface Permissions {
  run: boolean;
  edit: boolean;
  role: string;
}

/** What the current user may do (`me.can`); nothing until `/me` answered. */
export function usePermissions(): Permissions {
  const me = useMe();
  return { run: me.data?.can.run ?? false, edit: me.data?.can.edit ?? false, role: me.data?.role ?? "viewer" };
}

export const RUN_DENIED = "Your role (viewer) cannot start or cancel runs";
export const EDIT_DENIED = "Only administrators can change the configuration";
