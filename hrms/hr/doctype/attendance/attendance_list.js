frappe.listview_settings["Attendance"] = {
	add_fields: ["status", "attendance_date", "late_entry", "early_exit", "short_hours"],

	get_indicator: function (doc) {
		const short = { Present: __("P"), Absent: __("AB"), "On Leave": __("L"), "Work From Home": __("WFH") };
		const label = short[doc.status] || __(doc.status);
		if (
			(doc.late_entry || doc.early_exit || doc.short_hours) &&
			["Present", "Work From Home", "Half Day"].includes(doc.status)
		) {
			const marks = [];
			if (doc.late_entry) marks.push(__("Late"));
			if (doc.early_exit) marks.push(__("Early Exit"));
			if (doc.short_hours) marks.push(__("Short Hours"));
			const field = ["late_entry", "early_exit", "short_hours"].find((f) => doc[f]);
			const filter = field + ",=,1";
			return [[label, ...marks].join(" · "), "red", filter];
		} else if (["Present", "Work From Home"].includes(doc.status)) {
			return [label, "green", "status,=," + doc.status];
		} else if (["Absent", "On Leave"].includes(doc.status)) {
			return [label, "red", "status,=," + doc.status];
		} else if (doc.status == "Half Day") {
			return [__(doc.status), "orange", "status,=," + doc.status];
		}
	},
	refresh: function (list_view) {
		const names = list_view.data.map((doc) => doc.name);
		if (!names.length) return;

		frappe
			.call({
				method: "hrms.hr.doctype.attendance.attendance.get_list_marks",
				args: { names },
			})
			.then((r) => {
				list_view.attendance_marks = r.message;
				list_view.render_list();
			});
	},

	add_status_icons: function (list_view) {
		const tip = (text, content) =>
			`<span class="attendance-tip" data-tip="${frappe.utils.escape_html(text)}" style="margin-right:8px">${content}</span>`;
		const get_badge = list_view.get_indicator_html.bind(list_view);

		list_view.get_indicator_html = (doc, show_workflow_state) => {
			const marks = list_view.attendance_marks?.[doc.name];
			let badge = get_badge(doc, show_workflow_state);
			// the badge shows a short code, so its tooltip spells out the status
			if (doc.docstatus === 1) {
				const text = [__(doc.status), marks?.info].filter(Boolean).join("\n");
				badge = tip(text, badge.replace(/title="[^"]*"/, ""));
			}
			if (!marks) return badge;

			// a warning replaces the status when the day's entry is incomplete
			const status = marks.missing
				? tip(__("Missing attendance"), `<span style="font-size:15px">&#9888;&#65039;</span>`)
				: badge;
			const request = marks.requests
				? tip(marks.requests, `<span style="font-size:15px">&#128221;</span>`)
				: "";
			return `<span>${status}${request}</span>`;
		};

		this.bind_tooltips();
	},

	bind_tooltips: function () {
		// native title tooltips are slow and unreliable here, so show one right away
		const hide = () => $(".attendance-tooltip").remove();

		$(document)
			.off(".attendance_tip")
			.on("mouseenter.attendance_tip", ".attendance-tip", function () {
				hide();
				const box = this.getBoundingClientRect();
				$('<div class="attendance-tooltip"></div>')
					.text($(this).attr("data-tip"))
					.css({
						position: "fixed",
						top: box.bottom + 6,
						left: box.left,
						zIndex: 2000,
						whiteSpace: "pre-line",
						pointerEvents: "none",
						padding: "6px 10px",
						borderRadius: 6,
						fontSize: 13,
						background: "var(--gray-900)",
						color: "var(--gray-50)",
					})
					.appendTo(document.body);
			})
			.on("mouseleave.attendance_tip click.attendance_tip", ".attendance-tip", hide);
		frappe.router.on("change", hide);
	},

	onload: function (list_view) {
		let me = this;
		this.add_status_icons(list_view);
		if (frappe.perm.has_perm("Attendance", 0, "create")) {
			list_view.page.add_inner_button(__("Mark Attendance"), function () {
				let first_day_of_month = moment().startOf("month");

				if (moment().toDate().getDate() === 1) {
					first_day_of_month = first_day_of_month.subtract(1, "month");
				}

				let dialog = new frappe.ui.Dialog({
					title: __("Mark Attendance"),
					fields: [
						{
							fieldname: "employee",
							label: __("For Employee"),
							fieldtype: "Link",
							options: "Employee",
							get_query: () => {
								return {
									query: "erpnext.controllers.queries.employee_query",
								};
							},
							reqd: 1,
							onchange: () => me.reset_dialog(dialog),
						},
						{
							fieldtype: "Section Break",
							fieldname: "time_period_section",
							hidden: 1,
						},
						{
							label: __("Start"),
							fieldtype: "Date",
							fieldname: "from_date",
							reqd: 1,
							default: frappe.datetime.obj_to_str(first_day_of_month),
							onchange: () => me.get_unmarked_days(dialog),
						},
						{
							label: __("Status"),
							fieldtype: "Select",
							fieldname: "status",
							options: ["Present", "Absent", "Half Day", "Work From Home"],
							reqd: 1,
						},
						{
							fieldtype: "Column Break",
							fieldname: "time_period_column",
						},
						{
							label: __("End"),
							fieldtype: "Date",
							fieldname: "to_date",
							reqd: 1,
							default: frappe.datetime.obj_to_str(moment()),
							onchange: () => me.get_unmarked_days(dialog),
						},
						{
							label: __("Shift"),
							fieldtype: "Link",
							fieldname: "shift",
							options: "Shift Type",
						},

						{
							fieldtype: "Section Break",
							fieldname: "days_section",
							hidden: 1,
						},
						{
							label: __("Exclude Holidays"),
							fieldtype: "Check",
							fieldname: "exclude_holidays",
							onchange: () => me.get_unmarked_days(dialog),
						},
						{
							label: __("Unmarked Attendance for days"),
							fieldname: "unmarked_days",
							fieldtype: "MultiCheck",
							options: [],
							columns: 2,
							select_all: true,
						},
					],
					primary_action(data) {
						if (cur_dialog.no_unmarked_days_left) {
							frappe.msgprint(
								__(
									"Attendance from {0} to {1} has already been marked for the Employee {2}",
									[data.from_date, data.to_date, data.employee],
								),
							);
						} else {
							frappe.confirm(
								__("Mark attendance as {0} for {1} on selected dates?", [
									data.status,
									data.employee,
								]),
								() => {
									frappe.call({
										method: "hrms.hr.doctype.attendance.attendance.mark_bulk_attendance",
										args: {
											data: data,
										},
									});
								},
							);
						}
						dialog.hide();
						list_view.refresh();
					},
					primary_action_label: __("Mark Attendance"),
				});
				dialog.show();
			});
		}
	},

	reset_dialog: function (dialog) {
		let fields = dialog.fields_dict;

		dialog.set_df_property("time_period_section", "hidden", fields.employee.value ? 0 : 1);
		dialog.set_df_property("days_section", "hidden", 1);
		dialog.set_df_property("unmarked_days", "options", []);
		dialog.no_unmarked_days_left = false;
		fields.exclude_holidays.value = false;

		fields.to_date.datepicker.update({
			maxDate: moment().toDate(),
		});

		this.get_unmarked_days(dialog);
	},

	get_unmarked_days: function (dialog) {
		let fields = dialog.fields_dict;
		if (fields.employee.value && fields.from_date.value && fields.to_date.value) {
			dialog.set_df_property("days_section", "hidden", 0);
			dialog.set_df_property("status", "hidden", 0);
			dialog.set_df_property("exclude_holidays", "hidden", 0);
			dialog.no_unmarked_days_left = false;

			frappe
				.call({
					method: "hrms.hr.doctype.attendance.attendance.get_unmarked_days",
					async: false,
					args: {
						employee: fields.employee.value,
						from_date: fields.from_date.value,
						to_date: fields.to_date.value,
						exclude_holidays: fields.exclude_holidays.value,
					},
				})
				.then((r) => {
					var options = [];

					for (var d in r.message) {
						var momentObj = moment(r.message[d], "YYYY-MM-DD");
						var date = momentObj.format("DD-MM-YYYY");
						options.push({
							label: date,
							value: r.message[d],
							checked: 1,
						});
					}

					dialog.set_df_property(
						"unmarked_days",
						"options",
						options.length > 0 ? options : [],
					);
					dialog.no_unmarked_days_left = options.length === 0;
				});
		}
	},
};
