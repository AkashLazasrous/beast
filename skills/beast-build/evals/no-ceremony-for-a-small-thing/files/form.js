const button = document.querySelector("#order button");
button.addEventListener("click", () => {
  button.disabled = true;
  button.textContent = "Sending";
  setTimeout(() => { button.textContent = "Sumbit"; button.disabled = false; }, 4000);
});
