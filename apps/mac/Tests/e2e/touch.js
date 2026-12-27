// Run by the test build of the app on every page: signs in with the demo account and turns Touch ID on in Settings.
(() => {
  const type = (el, value) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(el, value);
    el.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const when = (find, act) => {
    const timer = setInterval(() => {
      const el = find();
      if (!el) return;
      clearInterval(timer);
      setTimeout(() => act(el), 300);
    }, 100);
  };
  if (location.pathname === "/login") {
    when(() => document.querySelector("input[name=password]"), (el) => {
      type(document.querySelector("input[name=email]"), "demo@example.com");
      type(el, "demo-password-123");
      setTimeout(() => el.form.requestSubmit(), 200);
    });
  } else if (location.pathname === "/projects") {
    when(() => [...document.querySelectorAll("li button")].find((b) => b.textContent.trim() === "Open"), (button) => button.click());
  } else if (location.pathname !== "/settings") {
    location.assign("/settings");
  } else {
    when(() => [...document.querySelectorAll("button")].filter((b) => b.textContent === "Turn on")[1], (button) => {
      button.click();
      when(() => document.querySelector("form[aria-label='Turn on Touch ID'] input"), (el) => {
        type(el, "demo-password-123");
        setTimeout(() => el.form.requestSubmit(), 200);
      });
    });
  }
})();
