// The desk only offers 24-hour formats. The boot info switches it to "hh:mm A" (see extend_bootinfo),
// this adapts the parts that do not understand that format.

// used to build stored values, which must stay in 24-hour format
frappe.datetime.get_datetime_as_string = (value) =>
	moment(value).format(frappe.defaultDateFormat + " " + frappe.defaultTimeFormat);

// the time picker writes AM/PM as "AA" rather than "A"
const PICKER_TIME_FORMAT = "hh:mm AA";

for (const [control, method] of [
	[frappe.ui.form.ControlTime, "set_time_options"],
	[frappe.ui.form.ControlDatetime, "set_date_options"],
]) {
	const original = control.prototype[method];
	control.prototype[method] = function (...args) {
		original.apply(this, args);
		this.datepicker_options.timeFormat = PICKER_TIME_FORMAT;
	};
}
