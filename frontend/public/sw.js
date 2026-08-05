// SYNC Service Worker — Web Push 수신 및 OS 알림 표시

self.addEventListener("push", (event) => {
  const data = event.data
    ? event.data.json()
    : { title: "SYNC", body: "새 알림이 있습니다." };

  event.waitUntil(
    self.registration.showNotification(data.title, {
      body: data.body,
      icon: "/favicon.ico",
      tag: "sync-nudge",     // 동일 태그는 덮어씌워 알림 스택 방지
      renotify: true,        // 덮어쓰더라도 진동/소리 재실행
      requireInteraction: false,
    })
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();

  event.waitUntil(
    clients
      .matchAll({ type: "window", includeUncontrolled: true })
      .then((clientList) => {
        // 이미 열린 탭이 있으면 포커스
        for (const client of clientList) {
          if (client.url.startsWith(self.location.origin) && "focus" in client) {
            return client.focus();
          }
        }
        // 없으면 새 탭
        if (clients.openWindow) {
          return clients.openWindow("/");
        }
      })
  );
});
