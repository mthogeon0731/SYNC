// SYNC Service Worker — Web Push 수신 및 OS 알림 표시

// 수정한 sw.js가 탭을 모두 닫지 않아도 바로 적용되고, 열린 탭도 제어해 알림 클릭 시 navigate가 동작하도록
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
  let data = { title: "SYNC", body: "새 알림이 있습니다." };
  if (event.data) {
    try {
      data = event.data.json();
    } catch {
      // JSON이 아닌 payload(DevTools 테스트 push 등)도 알림은 띄움 — 예외로 끝나면 브라우저 기본 알림만 뜸
      data = { title: "SYNC", body: event.data.text() };
    }
  }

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
        // 이미 열린 탭이 있으면 포커스 — 넛지 카드가 있는 홈('/')이 아니면 홈으로 이동
        for (const client of clientList) {
          if (client.url.startsWith(self.location.origin) && "focus" in client) {
            const onHome = new URL(client.url).pathname === "/";
            // 서비스 워커 제어 밖의 탭(강력 새로고침 등)은 navigate가 거부되므로 포커스만 유지
            return client.focus().then((c) => (onHome ? c : c.navigate("/").catch(() => c)));
          }
        }
        // 없으면 새 탭
        if (clients.openWindow) {
          return clients.openWindow("/");
        }
      })
  );
});
