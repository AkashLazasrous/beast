// VAT of a price, rounded to whole cents, half a cent up
function vat(price, percent) {
  return Math.round(price * percent) / 100;
}

module.exports = { vat };
