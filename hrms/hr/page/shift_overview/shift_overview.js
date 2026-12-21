frappe.pages["shift-overview"].on_page_load = (wrapper) => {
	const page = frappe.ui.make_app_page({
		parent: wrapper,
		title: __("Shift Assignment"),
		single_column: true,
	});
	page.add_inner_button(__("All Records"), () => frappe.set_route("List", "Shift Assignment"));
	page.add_inner_button(__("Shift Assignment Tool"), () =>
		frappe.set_route("Form", "Shift Assignment Tool"),
	);
	page.add_inner_button(__("Roster"), () => (window.location.href = "/hr/roster"));
	wrapper.shift_overview = new ShiftOverview(page);
};

frappe.pages["shift-overview"].on_page_show = (wrapper) => {
	// employees who cannot assign shifts keep the list of their own assignments
	if (!frappe.model.can_create("Shift Assignment")) {
		frappe.set_route("List", "Shift Assignment");
		return;
	}
	wrapper.shift_overview.refresh();
};

const PAGE_PATH = "hrms.hr.page.shift_overview.shift_overview";
const esc = (value) => frappe.utils.escape_html(value || "");

class ShiftOverview {
	constructor(page) {
		this.$body = $('<div class="shift-overview"></div>').appendTo(page.body);
		this.$body.on("click", "tr[data-shift]", (e) =>
			this.open_shift($(e.currentTarget).attr("data-shift")),
		);
	}

	async refresh() {
		const { message: shifts } = await frappe.call(`${PAGE_PATH}.get_shifts`);
		const time = (value) => moment(value, "HH:mm:ss").format("hh:mm A");
		const rows = shifts.map(
			(shift) => `<tr data-shift="${esc(shift.name)}" style="cursor: pointer">
				<td>${esc(shift.name)}</td>
				<td>${time(shift.start_time)} - ${time(shift.end_time)}</td>
				<td><a>${
					shift.employee_count
						? __("{0} Employees", [shift.employee_count])
						: "+ " + __("Assign Employees")
				}</a></td>
			</tr>`,
		);
		this.$body.html(`<table class="table table-hover">
			<thead><tr><th>${__("Shift Name")}</th><th>${__("Shift Time")}</th>
			<th>${__("Assigned Employees")}</th></tr></thead>
			<tbody>${rows.join("")}</tbody></table>`);
	}

	async open_shift(shift_type) {
		const { message } = await frappe.call(`${PAGE_PATH}.get_shift_employees`, { shift_type });
		const add = new Set();
		const remove = new Set();
		// only the current assignees are listed until the user asks to add someone
		let adding = !message.assigned.length;

		const dialog = new frappe.ui.Dialog({
			title: __("Assign Employee - {0}", [shift_type]),
			size: "extra-large",
			fields: [
				{ fieldname: "search", fieldtype: "Data", label: __("Search") },
				{ fieldtype: "Section Break" },
				{ fieldname: "employees", fieldtype: "HTML" },
			],
			primary_action_label: __("Save"),
			primary_action: async () => {
				if (!add.size && !remove.size) return dialog.hide();
				await frappe.call({
					method: `${PAGE_PATH}.update_shift_employees`,
					args: {
						shift_type,
						add: [...add],
						remove: [...remove],
					},
					freeze: true,
				});
				dialog.hide();
				frappe.show_alert({ message: __("Shift updated"), indicator: "green" });
				this.refresh();
			},
		});
		dialog.$wrapper.find(".modal-dialog").addClass("modal-dialog-centered");

		const $list = dialog.fields_dict.employees.$wrapper;
		const render = () => {
			const search = (dialog.get_value("search") || "").toLowerCase();
			const all = [...message.assigned, ...message.unassigned];
			const is_assigned = (e) =>
				add.has(e.name) || (message.assigned.includes(e) && !remove.has(e.name));
			const column = (assigned) => {
				const people = all.filter((e) => is_assigned(e) === assigned);
				const rows = people
					.filter((e) => `${e.employee_name} ${e.department}`.toLowerCase().includes(search))
					.map((e) => {
						const details = [e.department];
						if (!assigned && e.current_shift) {
							details.push(__("Now in {0}", [e.current_shift]));
						}
						if (assigned && add.has(e.name)) {
							details.push(__("New - not saved yet"));
						} else if (assigned) {
							details.push(
								__("From {0}", [frappe.datetime.str_to_user(e.since)]) +
									(e.until
										? " " + __("to {0}", [frappe.datetime.str_to_user(e.until)])
										: ""),
								__("Assigned by {0}", [e.assigned_by]),
							);
						}
						const permanent =
							assigned && e.weekly && !add.has(e.name)
								? `<button class="btn btn-xs btn-default mr-2" data-action="add"
									data-employee="${esc(e.name)}">${__("Stop weekly repeat")}</button>`
								: "";
						return `<div class="py-2 border-bottom" style="display: flex; justify-content: space-between; align-items: center; gap: 8px">
							<div><div>${esc(e.employee_name)}</div>
							<div class="text-muted small">${details.filter(Boolean).map(esc).join(" · ")}</div></div>
							<div class="text-nowrap">${permanent}<button class="btn btn-xs btn-default"
								data-action="${assigned ? "remove" : "add-new"}" data-employee="${esc(e.name)}">
								${assigned ? __("Remove") : "+ " + __("Add")}</button></div>
						</div>`;
					});
				const title = assigned ? __("Assigned Employee") : __("Un-Assigned Employee");
				const width = assigned && (!adding || all.every(is_assigned)) ? 12 : 6;
				if (!assigned && (!adding || !people.length)) return "";
				return `<div class="col-sm-${width}"><h5>${title} (${people.length})</h5>
					<div style="max-height: 60vh; overflow-y: auto">${rows.join("")}</div></div>`;
			};
			const add_button =
				!adding && !all.every(is_assigned)
					? `<div class="text-right mb-2"><button class="btn btn-xs btn-default"
						data-action="show-unassigned">+ ${__("Add Employees")}</button></div>`
					: "";
			$list.html(`${add_button}<div class="row">${column(false)}${column(true)}</div>`);
		};

		$list.on("click", "button[data-action]", (e) => {
			const { action, employee } = e.currentTarget.dataset;
			if (action === "show-unassigned") {
				adding = true;
			} else if (action === "remove") {
				// undo an unsaved addition, else mark for removal
				if (!add.delete(employee)) remove.add(employee);
			} else if (action === "add") {
				add.add(employee);
			} else if (!remove.delete(employee)) {
				add.add(employee);
			}
			render();
		});
		dialog.fields_dict.search.$input.on("input", render);
		dialog.show();
		render();
	}
}
