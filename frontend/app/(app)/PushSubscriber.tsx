"use client";

import { usePushSubscription } from "@/hooks/usePushSubscription";

export function PushSubscriber() {
  usePushSubscription();
  return null;
}
